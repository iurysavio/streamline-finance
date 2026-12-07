"""UI pages for the local app; all personal data access is explicit and server-side."""

from __future__ import annotations

import os
import re
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal
from difflib import get_close_matches
from pathlib import Path

import httpx2 as httpx
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from streamline_finance.categorization import (
    CategorizationRule,
    CategorizationStatus,
    suggest_description,
)
from streamline_finance.demo_data import (
    append_demo_import,
    make_demo_transactions,
    review_demo_transaction,
)
from streamline_finance.domain import Category, Money, MovementType, Person, SourceKind, Transaction
from streamline_finance.importers.nubank import preview_nubank_csv
from streamline_finance.rules import HistoricalRuleError, load_expense_rules
from streamline_finance.storage import StoredTransaction
from streamline_finance.ui_summary import (
    PeriodComparison,
    SpendingTrendPoint,
    budget_actual,
    build_spending_trend,
    cash_flow_transactions,
    category_highlights,
    compare_spending_periods,
    format_brl,
    in_reporting_range,
    purchase_view_transactions,
    spending_by_category,
    summarize_cash_movements,
    top_expenses,
)

DEFAULT_API_URL = "http://127.0.0.1:8000"
HISTORICAL_WORKBOOK_CANDIDATES = (
    Path("data/historical/ControleFinanceiro_VR.xlsx"),
    Path("data/historical/ControleFinanceiro_VR-2.xlsx"),
    Path("data/reference/ControleFinanceiro.xlsx"),
)


def _mode() -> str:
    return st.session_state.get("data_mode", "demo")


def _person_map() -> dict[str, Person]:
    return {
        "Iury": Person.SELF,
        "Ana Clara": Person.SPOUSE,
        "Compartilhado": Person.SHARED,
    }


def _person_label(person: str) -> str:
    return {"self": "Iury", "spouse": "Ana Clara", "shared": "Compartilhado"}.get(
        person, "Desconhecido"
    )


def _demo_transactions() -> tuple[Transaction, ...]:
    if "demo_transactions" not in st.session_state:
        st.session_state["demo_transactions"] = make_demo_transactions()
    return st.session_state["demo_transactions"]


def filter_analysis_transactions(transactions, *, macro: str | None, micro: str | None) -> tuple:
    return tuple(
        row
        for row in transactions
        if (
            macro is None
            or (row.category.macro == macro if row.category else macro == "Sem categoria")
        )
        and (micro is None or (row.category.micro == micro if row.category else micro == "Revisar"))
    )


def _set_monthly_granularity() -> None:
    st.session_state["analysis_granularity"] = "Mês a mês"


def _api_url() -> str:
    return os.environ.get("STREAMLIT_FINANCE_API_URL", DEFAULT_API_URL).rstrip("/")


def _api_get(path: str, **params):
    try:
        return httpx.get(f"{_api_url()}{path}", params=params, timeout=2.0)
    except httpx.HTTPError:
        return None


def _api_post(path: str, *, data=None, files=None, json=None):
    try:
        return httpx.post(f"{_api_url()}{path}", data=data, files=files, json=json, timeout=20.0)
    except httpx.HTTPError:
        return None


def _api_put(path: str, *, json=None):
    try:
        return httpx.put(f"{_api_url()}{path}", json=json, timeout=10.0)
    except httpx.HTTPError:
        return None


def _api_delete(path: str, **params):
    try:
        return httpx.delete(f"{_api_url()}{path}", params=params, timeout=10.0)
    except httpx.HTTPError:
        return None


def _api_offline_message() -> None:
    st.error(
        "Não conectei à API local. Inicie outro terminal com "
        "`uv run uvicorn streamline_finance.api:app --host 127.0.0.1 --port 8000`."
    )


def _real_transactions() -> tuple[StoredTransaction, ...] | None:
    response = _api_get("/transactions")
    if response is None:
        _api_offline_message()
        return None
    if response.status_code != 200:
        st.error("Não consegui ler os dados locais. Confira a API e tente novamente.")
        return None
    transactions: list[StoredTransaction] = []
    for row in response.json()["transactions"]:
        category = (
            Category(row["category"]["macro"], row["category"]["micro"])
            if row["category"]
            else None
        )
        transactions.append(
            StoredTransaction(
                transaction_id=row["transaction_id"],
                source_key=row["source_key"],
                description=row["description"],
                amount_minor_units=row["amount_minor_units"],
                currency=row["currency"],
                movement_type=MovementType(row["movement_type"]),
                person=Person(row["person"]),
                occurred_on=date.fromisoformat(row["occurred_on"]),
                posted_on=date.fromisoformat(row["posted_on"]) if row["posted_on"] else None,
                category=category,
                source_kind=SourceKind(row["source_kind"]),
                invoice_month=row.get("invoice_month"),
                invoice_id=row.get("invoice_id"),
                linked_invoice_id=row.get("linked_invoice_id"),
                purchase_kind=row.get("purchase_kind"),
                purchase_kind_suggestion=row.get("purchase_kind_suggestion"),
            )
        )
    return tuple(transactions)


def _transactions_for_mode() -> tuple[StoredTransaction, ...] | tuple[Transaction, ...] | None:
    if _mode() == "demo":
        return _demo_transactions()
    return _real_transactions()


def render_analysis_page() -> None:
    st.title("Análise de gastos")
    view_label = st.radio(
        "Visão do painel",
        ("Gastos por compra", "Fluxo de caixa"),
        horizontal=True,
        key="analysis_view",
    )
    if _mode() == "demo":
        st.warning("Modo Demo: dados inteiramente fictícios; alterações ficam só nesta sessão.")

    source_transactions = _transactions_for_mode()
    if source_transactions is None:
        return
    cash_view = view_label == "Fluxo de caixa"
    transactions = (
        cash_flow_transactions(source_transactions)
        if cash_view
        else purchase_view_transactions(source_transactions)
    )

    today = date.today()
    default_start = date(today.year, today.month, 1) if today.month > 1 else date(today.year, 1, 1)
    date_col, person_col = st.columns([2, 1])
    selected_dates = date_col.date_input(
        "  Período",
        value=(default_start, today),
        key="analysis_date_range",
    )
    person_choice = person_col.selectbox(
        "Pessoa",
        ("Todos", "Iury", "Ana Clara", "Compartilhado"),
        key="analysis_person",
    )
    if not isinstance(selected_dates, tuple) or len(selected_dates) != 2:
        st.info("Escolha as duas datas do período para mostrar a análise.")
        return
    start, end = selected_dates
    if start > end:
        st.error("A data inicial precisa ser anterior à data final.")
        return
    if not cash_view and any(
        isinstance(row, StoredTransaction) and row.invoice_month for row in transactions
    ):
        start = start.replace(day=1)
        end = date(end.year, end.month, monthrange(end.year, end.month)[1])
        st.caption(
            "Faturas/parcelas são somadas por mês completo; compras à vista mantêm sua data exata."
        )
    person_filtered = tuple(
        row
        for row in transactions
        if person_choice == "Todos" or row.person is _person_map()[person_choice]
    )
    categories = [row.category for row in person_filtered if row.category is not None]
    has_uncategorized = any(
        row.movement_type is MovementType.EXPENSE and row.category is None
        for row in person_filtered
    )
    macros = ["Todas", *sorted({category.macro for category in categories})]
    if has_uncategorized:
        macros.append("Sem categoria")
    macro_col, micro_col = st.columns(2)
    macro_choice = macro_col.selectbox("Macrocategoria", macros, key="analysis_macro_filter")
    if st.session_state.get("analysis_macro_for_micro") != macro_choice:
        st.session_state["analysis_micro_filter"] = "Todas"
        st.session_state["analysis_macro_for_micro"] = macro_choice
    if macro_choice == "Sem categoria":
        micros = ["Todas", "Revisar"]
    else:
        micros = [
            "Todas",
            *sorted(
                {
                    category.micro
                    for category in categories
                    if macro_choice == "Todas" or category.macro == macro_choice
                }
            ),
        ]
        if macro_choice == "Todas" and has_uncategorized:
            micros.append("Revisar")
    micro_choice = micro_col.selectbox("Microcategoria", micros, key="analysis_micro_filter")
    filtered = filter_analysis_transactions(
        person_filtered,
        macro=None if macro_choice == "Todas" else macro_choice,
        micro=None if micro_choice == "Todas" else micro_choice,
    )

    summary_mode = "demo" if _mode() == "demo" else "real"
    st.subheader(
        "💸 Saída de caixa do período" if cash_view else "💸 Gasto líquido do período",
        help=(
            "Despesas bancárias confirmadas e pagamentos vinculados a faturas, "
            "considerando estornos e parcelas não distribuídas."
            if cash_view
            else "Despesas confirmadas menos estornos no intervalo e pessoa escolhidos."
        ),
    )
    monthly_invoice_rows = tuple(
        row
        for row in filtered
        if isinstance(row, StoredTransaction) and row.invoice_month is not None
    )
    total_points = build_spending_trend(
        filtered,
        start=start,
        end=end,
        granularity="month",
        dimension="total",
    )
    total_minor = sum(point.amount_minor_units for point in total_points)
    largest_category, largest_amount, best_category, previous_amount, current_amount = (
        category_highlights(
            filtered,
            start=start,
            end=end,
            compare_by_month=not cash_view and bool(monthly_invoice_rows),
        )
    )
    all_expenses = top_expenses(filtered, start=start, end=end, limit=None)
    cards = st.columns(4)
    cards[0].metric(
        "Saídas de caixa" if cash_view else "Gastos confirmados", format_brl(total_minor)
    )
    cards[1].metric(
        "Maior microcategoria",
        format_brl(largest_amount) if largest_category else "—",
        help=" / ".join(largest_category) if largest_category else "Sem categoria no período",
    )
    if largest_category:
        cards[1].caption(" / ".join(largest_category))
    cards[2].metric(
        "Maior economia", format_brl(previous_amount - current_amount) if best_category else "—"
    )
    if best_category:
        cards[2].caption(
            f"{' / '.join(best_category)}: {format_brl(previous_amount)} → "
            f"{format_brl(current_amount)}"
        )
    else:
        cards[2].caption("Nenhuma redução no período")
    cards[3].metric(
        "Maior despesa", format_brl(all_expenses[0].amount_minor_units) if all_expenses else "—"
    )
    if all_expenses:
        cards[3].caption(_split_description(all_expenses[0].description)[1])

    movements = summarize_cash_movements(
        source_transactions,
        start=selected_dates[0],
        end=selected_dates[1],
        person=_person_map()[person_choice].value if person_choice != "Todos" else None,
        cash_view=cash_view,
    )
    if (
        movements.income_minor_units
        or movements.transfers_in_minor_units
        or movements.transfers_out_minor_units
    ):
        st.subheader("Receitas e transferências bancárias")
        movement_cards = st.columns(3)
        movement_cards[0].metric("Receitas líquidas", format_brl(movements.income_minor_units))
        movement_cards[1].metric(
            "Transferências recebidas", format_brl(movements.transfers_in_minor_units)
        )
        movement_cards[2].metric(
            "Transferências enviadas", format_brl(movements.transfers_out_minor_units)
        )

    breakdown = spending_by_category(filtered, start=start, end=end)
    if cash_view and ("Fatura", "Pagamento não distribuído") in breakdown:
        st.warning(
            "Pagamentos parciais ou faturas não totalmente revisadas aparecem "
            "sem rateio por categoria."
        )
    if not cash_view:
        suspected_payments = suspected_card_payment_expenses(
            source_transactions,
            start=start,
            end=end,
            person=_person_map()[person_choice].value if person_choice != "Todos" else None,
        )
        if suspected_payments:
            st.warning(
                f"{len(suspected_payments)} pagamento(s) com aparência de fatura ainda "
                "estão como despesa. A visão por compra pode contar o pagamento "
                "além das compras do cartão."
            )
            if st.button("Revisar pagamentos de fatura", key="review-unlinked-card-payments"):
                st.session_state["data_mode_label"] = "Meus dados locais"
                st.session_state["review_view"] = "Já revisadas"
                st.session_state["correction-search"] = "fatura"
                st.session_state["correction-kind"] = "Despesa"
                st.switch_page("pages/3_Revisar.py")
        unknown = sum(
            row.purchase_kind is None
            for row in monthly_invoice_rows
            if row.movement_type is MovementType.EXPENSE
        )
        if unknown:
            st.warning(
                f"{unknown} lançamento(s) do cartão sem definição de à vista/parcela; "
                "mostrados por competência até a revisão."
            )

    control_col, dimension_col = st.columns(2)
    granularity_label = control_col.radio(
        "Ver por período",
        ("Mês a mês", "Semana a semana", "Dia a dia"),
        horizontal=True,
        key="analysis_granularity",
    )
    granularity = {
        "Mês a mês": "month",
        "Semana a semana": "week",
        "Dia a dia": "day",
    }[granularity_label]
    dimension_label = dimension_col.selectbox(
        "Detalhar por",
        ("Total", "Pessoa", "Macrocategoria", "Microcategoria"),
        key="analysis_dimension",
    )
    dimension = {
        "Total": "total",
        "Pessoa": "person",
        "Macrocategoria": "macro",
        "Microcategoria": "micro",
    }[dimension_label]
    trend_rows = (
        tuple(row for row in filtered if row not in monthly_invoice_rows)
        if not cash_view and granularity != "month"
        else filtered
    )
    if trend_rows != filtered:
        monthly_minor = sum(
            point.amount_minor_units
            for point in build_spending_trend(
                monthly_invoice_rows, start=start, end=end, granularity="month", dimension="total"
            )
        )
        st.caption(
            f"Parcelas/lançamentos sem dia de gasto no gráfico: {format_brl(monthly_minor)} "
            "(incluídos no total mensal)."
        )
        st.button("Ver mês a mês", key="invoice-go-monthly", on_click=_set_monthly_granularity)
    trend = build_spending_trend(
        trend_rows,
        start=start,
        end=end,
        granularity=granularity,
        dimension=dimension,
    )

    if not trend:
        st.info("Nenhum gasto confirmado neste período e filtro.")
    else:
        chart = _trend_chart(
            trend,
            granularity,
            dimension,
            y_title="Saída de caixa (R$)" if cash_view else "Gasto líquido (R$)",
        )
        st.plotly_chart(chart, width="stretch", config={"scrollZoom": False, "displaylogo": False})
        if dimension == "person":
            st.caption("Selecione uma pessoa no filtro para isolar seus gastos.")
        elif dimension in {"macro", "micro"}:
            st.caption("O gráfico mostra uma dimensão por vez para manter a leitura clara.")

    st.subheader(
        "📋 Desembolsos no período" if cash_view else "📋 Maiores gastos no período",
        help=("Transações individuais no intervalo/pessoa selecionados. Estornos não entram."),
    )
    if all_expenses:
        _expense_table(all_expenses, start, end)
    else:
        st.info("Nenhum gasto individual no período selecionado.")

    st.subheader(
        "↔️ Comparação com o período anterior",
        help=(
            "Compara os mesmos filtros contra os dias imediatamente anteriores, "
            "em intervalo de igual duração."
        ),
    )
    person_code = _person_map()[person_choice].value if person_choice != "Todos" else None
    comparison = compare_spending_periods(
        filtered,
        start=start,
        end=end,
        person=person_code,
        compare_by_month=not cash_view and bool(monthly_invoice_rows),
    )
    comparison_col1, comparison_col2, comparison_col3 = st.columns(3)
    comparison_col1.metric(
        f"Selecionado ({start.isoformat()} — {end.isoformat()})",
        format_brl(comparison.current_total_minor_units),
    )
    comparison_col2.metric(
        "Anterior "
        f"({comparison.previous_start.isoformat()} — {comparison.previous_end.isoformat()})",
        format_brl(comparison.previous_total_minor_units),
    )
    _render_variation_card(comparison_col3, comparison.variation_percent)
    st.plotly_chart(
        _period_comparison_chart(
            comparison,
            title="Saída de caixa entre períodos iguais"
            if cash_view
            else "Gasto líquido entre períodos iguais",
            y_title="Saída de caixa (R$)" if cash_view else "Gasto líquido (R$)",
        ),
        width="stretch",
        config={"displaylogo": False},
    )

    if _mode() == "demo":
        missing_count = len(
            uncategorized_expenses(filtered, start=start, end=end, person=person_code)
        )
    else:
        missing_response = _api_get(
            "/transactions/uncategorized",
            start=start.isoformat(),
            end=end.isoformat(),
            person=person_code,
        )
        missing_count = (
            missing_response.json()["count"]
            if missing_response is not None and missing_response.status_code == 200
            else 0
        )
    if missing_count:
        st.warning(f"Há {missing_count} despesa(s) sem categoria neste período.")
        if st.button("Revisar transações sem categoria", key="jump-to-review"):
            if _mode() == "demo":
                st.session_state["review_uncategorized_only"] = True
            st.switch_page("pages/3_Revisar.py")
    st.caption(
        f"Fonte de dados: {'demonstração fictícia' if summary_mode == 'demo' else 'SQLite local'}."
    )


def uncategorized_expenses(
    transactions,
    *,
    start: date,
    end: date,
    person: str | None = None,
) -> tuple:
    return tuple(
        row
        for row in transactions
        if row.movement_type is MovementType.EXPENSE
        and row.category is None
        and in_reporting_range(row, start, end)
        and (person is None or row.person.value == person)
    )


def suspected_card_payment_expenses(
    transactions, *, start: date, end: date, person: str | None = None
) -> tuple:
    return tuple(
        row
        for row in transactions
        if row.movement_type is MovementType.EXPENSE
        and row.source_kind is SourceKind.BANK_ACCOUNT
        and getattr(row, "linked_invoice_id", None) is None
        and in_reporting_range(row, start, end)
        and (person is None or row.person.value == person)
        and "pagamento" in " ".join(row.description.casefold().split())
        and "fatura" in " ".join(row.description.casefold().split())
    )


def _period_comparison_chart(
    comparison: PeriodComparison,
    *,
    title: str = "Gasto líquido entre períodos iguais",
    y_title: str = "Gasto líquido (R$)",
) -> go.Figure:
    values = [comparison.previous_total_minor_units, comparison.current_total_minor_units]
    labels = [format_brl(value) for value in values]
    figure = go.Figure(
        go.Bar(
            x=["Anterior", "Selecionado"],
            y=[v / 100 for v in values],
            text=labels,
            customdata=labels,
            textposition="outside",
            marker_color="#4F8BF9",
            hovertemplate="%{x}<br>%{customdata}<extra></extra>",
        )
    )
    figure.update_layout(
        title=title,
        height=300,
        separators=",.",
        yaxis_title=y_title,
        yaxis_rangemode="tozero",
    )
    figure.update_yaxes(tickprefix="R$ ", tickformat=",.2f")
    return figure


def _top_expense_rows(expenses) -> list[dict[str, str]]:
    rows = []
    for item in expenses:
        get = item.get if isinstance(item, dict) else lambda key: getattr(item, key)
        occurred_on = get("occurred_on")
        payment, description = _split_description(get("description"))
        rows.append(
            {
                "Data": occurred_on.isoformat()
                if hasattr(occurred_on, "isoformat")
                else occurred_on,
                "Tipo de pagamento": payment,
                "Descrição": description,
                "Compra original": (get("purchase_on").isoformat() if get("purchase_on") else ""),
                "Competência": get("invoice_month") or "",
                "Pessoa": _person_label(get("person")),
                "Macro": get("category_macro"),
                "Micro": get("category_micro"),
                "Valor": format_brl(get("amount_minor_units")),
            }
        )
    return rows


def _split_description(description: str) -> tuple[str, str]:
    payment, separator, detail = description.partition(" - ")
    return (
        (payment.strip(), detail.strip())
        if separator and detail.strip()
        else ("Não informado", description)
    )


def _expense_table(expenses, start: date, end: date) -> None:
    rows = _top_expense_rows(expenses)
    frame = pd.DataFrame(rows)
    frame["_centavos"] = [item.amount_minor_units for item in expenses]
    frame["_invoice_month"] = [item.invoice_month or "" for item in expenses]
    if st.session_state.get("expense_date_bounds") != (start, end):
        st.session_state.pop("expense_dates", None)
        st.session_state["expense_date_bounds"] = (start, end)
    with st.expander("Filtrar despesas"):
        dates = st.date_input(
            "Data da despesa",
            value=(start, end),
            min_value=start,
            max_value=end,
            key="expense_dates",
        )
        text = st.text_input("Buscar descrição", key="expense_description")
        selections = {
            column: st.multiselect(
                column, sorted(frame[column].unique()), key=f"expense-filter-{column}"
            )
            for column in ("Tipo de pagamento", "Pessoa", "Macro", "Micro", "Competência")
        }
        minimum = st.number_input(
            "Valor mínimo (R$)", min_value=0.0, value=0.0, step=1.0, key="expense_min"
        )
        maximum = st.number_input(
            "Valor máximo (R$; 0 = sem limite)",
            min_value=0.0,
            value=0.0,
            step=1.0,
            key="expense_max",
        )
    if isinstance(dates, tuple) and len(dates) == 2:
        bank_rows = frame["_invoice_month"].eq("") & frame["Data"].between(
            dates[0].isoformat(), dates[1].isoformat()
        )
        invoice_rows = frame["_invoice_month"].between(
            dates[0].strftime("%Y-%m"), dates[1].strftime("%Y-%m")
        ) & frame["_invoice_month"].ne("")
        frame = frame[bank_rows | invoice_rows]
    if text:
        frame = frame[frame["Descrição"].str.contains(text, case=False, regex=False)]
    for column, selected in selections.items():
        if selected:
            frame = frame[frame[column].isin(selected)]
    from decimal import Decimal

    frame = frame[frame["_centavos"] >= int(Decimal(str(minimum)) * 100)]
    if maximum:
        frame = frame[frame["_centavos"] <= int(Decimal(str(maximum)) * 100)]
    st.caption(f"{len(frame)} despesa(s) encontrada(s).")
    st.dataframe(
        frame.drop(columns=["_centavos", "_invoice_month"]), width="stretch", hide_index=True
    )


def _variation_card_presentation(
    variation_percent: float | None,
) -> tuple[str, str, str]:
    if variation_percent is None:
        return (
            "—",
            "#9CA3AF",
            "Variação não calculável quando o período anterior não teve gasto.",
        )
    if variation_percent < 0:
        return (
            f"↓ −{abs(variation_percent):.1f}%",
            "#22C55E",
            "Queda de gastos no período comparado.",
        )
    if variation_percent > 0:
        return (
            f"↑ +{variation_percent:.1f}%",
            "#EF4444",
            "Aumento de gastos no período comparado.",
        )
    return "→ 0.0%", "#9CA3AF", "Gastos sem variação entre os períodos."


def _render_variation_card(card, variation_percent: float | None) -> None:
    """Render signed change with metric-sized text and explicit semantic color."""
    label, color, help_text = _variation_card_presentation(variation_percent)

    card.markdown(
        "<div style='min-height: 82px;'>"
        f"<div title='{help_text}' style='font-size:0.875rem; opacity:0.75; margin-bottom:0.4rem;'>"
        "Variação <span aria-hidden='true'>ⓘ</span></div>"
        f"<div style='font-size:2.25rem; line-height:1.2; font-weight:600; color:{color};'>"
        f"{label}</div></div>",
        unsafe_allow_html=True,
    )


def _trend_chart(
    points: tuple[SpendingTrendPoint, ...],
    granularity: str,
    dimension: str,
    *,
    y_title: str = "Gasto líquido (R$)",
) -> go.Figure:
    figure = go.Figure()
    periods = [
        date.fromisoformat(f"{point.period}-01")
        if granularity == "month"
        else date.fromisoformat(point.period)
        for point in points
    ]
    first, last = min(periods), max(periods)
    if granularity == "month":
        axis_start = first.replace(day=1)
        axis_end = date(last.year, last.month, monthrange(last.year, last.month)[1])
        tickformat = "%b %Y"
    else:
        padding = 3 if granularity == "day" and first == last else 7
        axis_start, axis_end = first - timedelta(days=padding), last + timedelta(days=padding)
        tickformat = "%d/%m/%Y"
    for group in sorted({point.group for point in points}):
        series = [point for point in points if point.group == group]
        figure.add_scatter(
            x=[
                point.period + "-01" if granularity == "month" else point.period for point in series
            ],
            y=[point.amount_minor_units / 100 for point in series],
            customdata=[format_brl(point.amount_minor_units) for point in series],
            name=_person_label(group) if dimension == "person" else group,
            mode="lines+markers",
            hovertemplate=f"%{{x|{tickformat}}}<br>%{{customdata}}<extra>%{{fullData.name}}</extra>",
        )
    figure.update_layout(height=380, separators=",.", yaxis_title=y_title, hovermode="closest")
    figure.update_yaxes(tickprefix="R$ ", tickformat=",.2f")
    figure.update_xaxes(
        type="date",
        range=[axis_start.isoformat(), axis_end.isoformat()],
        tickformat=tickformat,
        tickangle=-35,
    )
    return figure


def render_import_page() -> None:
    st.title("Importar extrato")
    if _mode() == "demo":
        st.warning("Demo Sandbox: ações alteram somente dados fictícios em memória.")
        _render_demo_import()
        return
    _render_real_import()


def _render_demo_import() -> None:
    st.caption("Envie um CSV fictício. Prévia e confirmação ficam apenas nesta sessão Demo.")
    person_label = st.selectbox("Pessoa do exemplo", tuple(_person_map()))
    uploaded = st.file_uploader("CSV sintético", type=["csv"], key="demo_csv_upload")
    if uploaded is not None and st.button("Gerar prévia fictícia"):
        response = _api_post(
            "/imports/preview",
            data={
                "source_key": "demo-upload",
                "person": _person_map()[person_label].value,
                "source_kind": SourceKind.BANK_ACCOUNT.value,
            },
            files={"file": (uploaded.name, uploaded.getvalue(), "text/csv")},
        )
        if response is None:
            _api_offline_message()
            return
        if response.status_code != 200:
            _show_api_error(response)
            return
        st.session_state["demo_upload_preview"] = {
            "content": uploaded.getvalue(),
            "person": _person_map()[person_label],
            "response": response.json(),
        }

    preview = st.session_state.get("demo_upload_preview")
    if preview is None:
        return
    payload = preview["response"]
    st.write(f"Prévia: {payload['transaction_count']} linha(s) sintéticas.")
    if payload["errors"]:
        for error in payload["errors"]:
            st.write(_safe_error(error))
        return
    st.dataframe(
        [
            {
                "Data": row["occurred_on"],
                "Descrição": row["description"],
                "Valor": format_brl(row["amount_minor_units"]),
                "Natureza": "Pendente",
            }
            for row in payload["transactions"]
        ],
        width="stretch",
        hide_index=True,
    )
    if payload["can_confirm"] and st.button("Adicionar ao Demo Sandbox em memória"):
        sandbox_preview = preview_nubank_csv(
            preview["content"],
            person=preview["person"],
            source_key="demo-generated",
        )
        st.session_state["demo_transactions"] = append_demo_import(
            _demo_transactions(), sandbox_preview.transactions
        )
        st.session_state.pop("demo_upload_preview", None)
        st.success(
            "Movimentações adicionadas somente à sessão. Nada foi gravado no banco ou em disco."
        )
        st.rerun()


def _render_real_import() -> None:
    st.caption("Faça uma prévia primeiro. Nada será salvo até você confirmar.")
    format_label = st.selectbox(
        "Formato do arquivo", ("Extrato Nubank", "Fatura C6", "Fatura Nubank")
    )
    import_format = {
        "Extrato Nubank": "nubank_statement",
        "Fatura C6": "c6_invoice",
        "Fatura Nubank": "nubank_invoice",
    }[format_label]
    invoice_month = None
    if import_format != "nubank_statement":
        invoice_date = st.date_input(
            "Competência da fatura (selecione qualquer dia do mês)",
            value=date.today(),
            key="invoice_month",
        )
        invoice_month = invoice_date.strftime("%Y-%m")
        st.info(
            "Confira a competência; parcelas originais são preservadas sem interpretação. "
            "Todos os lançamentos exigem revisão."
        )
        st.warning(
            "A conciliação com pagamento de fatura ainda não está implementada. "
            "Se o pagamento no extrato foi confirmado como despesa, o gasto pode ficar duplicado."
        )
    person_label = st.selectbox("Pessoa dona do extrato", tuple(_person_map()))
    source_key = st.text_input(
        "Identificação da conta/origem", placeholder="Ex.: nubank-conta-iury"
    )
    source_mapping_ack = st.checkbox(
        "Confirmei que essa identificação corresponde à conta ou cartão escolhido.",
        key="source_mapping_ack",
    )
    source_kind_label = st.selectbox("Tipo da origem", ("Conta bancária", "Cartão de crédito"))
    uploaded = st.file_uploader("Arquivo CSV", type=["csv"])
    rules = _review_rules()
    person = _person_map()[person_label].value
    source_kind = {
        "Conta bancária": SourceKind.BANK_ACCOUNT.value,
        "Cartão de crédito": SourceKind.CREDIT_CARD.value,
    }[source_kind_label]
    if import_format != "nubank_statement" and source_kind != SourceKind.CREDIT_CARD.value:
        st.warning("Selecione Cartão de crédito como tipo da origem para importar uma fatura.")
        return

    if st.button(
        "Gerar prévia",
        disabled=uploaded is None or not source_key.strip() or not source_mapping_ack,
    ):
        if uploaded is None:
            st.warning("Escolha um CSV antes de continuar.")
            return
        content = uploaded.getvalue()
        response = _api_post(
            "/imports/preview",
            data={
                "source_key": source_key.strip(),
                "person": person,
                "source_kind": source_kind,
                "import_format": import_format,
                **({"invoice_month": invoice_month} if invoice_month else {}),
            },
            files={"file": (uploaded.name, content, "text/csv")},
        )
        if response is None:
            _api_offline_message()
            return
        if response.status_code != 200:
            _show_api_error(response)
            return
        st.session_state["import_preview"] = {
            "content": content,
            "filename": uploaded.name,
            "source_key": source_key.strip(),
            "person": person,
            "source_kind": source_kind,
            "import_format": import_format,
            "invoice_month": invoice_month,
            "response": response.json(),
        }

    preview = st.session_state.get("import_preview")
    if not preview:
        return
    if (
        preview["source_key"] != source_key.strip()
        or preview["person"] != person
        or preview["source_kind"] != source_kind
        or preview.get("import_format", "nubank_statement") != import_format
        or preview.get("invoice_month") != invoice_month
    ):
        st.warning("A prévia aberta usa escolhas diferentes. Gere outra prévia antes de confirmar.")
        return
    _render_preview_and_confirmation(preview, rules)


def _render_preview_and_confirmation(preview: dict, rules: list[CategorizationRule]) -> None:
    payload = preview["response"]
    st.subheader("Prévia antes de salvar")
    st.write(f"Linhas válidas: {payload['transaction_count']}")
    if payload["errors"]:
        st.error("Há erros. Corrija o arquivo na origem e gere nova prévia.")
        for error in payload["errors"]:
            st.write(_safe_error(error))
        return
    if payload["transactions"]:
        st.dataframe(
            [
                {
                    "Data": row["occurred_on"],
                    "Descrição": row["description"],
                    "Valor": format_brl(row["amount_minor_units"]),
                    "Natureza": "Pendente de revisão",
                    "Categoria sugerida (se despesa)": _suggestion_label(row["description"], rules),
                    "Pessoa": _person_label(row["person"]),
                }
                for row in payload["transactions"]
            ],
            width="stretch",
            hide_index=True,
        )
        with st.expander("Colunas originais — revise antes de confirmar"):
            for index, row in enumerate(payload["transactions"], start=1):
                st.write(f"Linha {index}")
                source_fields = row["source_fields"]
                st.json(
                    source_fields
                    if preview.get("invoice_month")
                    else {
                        "Data": source_fields.get("Data", row["occurred_on"]),
                        "Valor": format_brl(row["amount_minor_units"]),
                        "Identificador": row["transaction_id"],
                        "Descrição": row["description"],
                    }
                )
    if not payload["can_confirm"]:
        st.warning("Confirmação indisponível até corrigir todas as linhas inválidas.")
        return
    confirm_ack = st.checkbox(
        "Revisei as linhas acima e quero salvar esta importação.",
        key="confirm_import_ack",
    )
    if confirm_ack and st.button("Confirmar importação", key="confirm-import"):
        response = _api_post(
            "/imports/confirm",
            data={
                "source_key": preview["source_key"],
                "person": preview["person"],
                "source_kind": preview["source_kind"],
                "confirmed": "true",
                "import_format": preview.get("import_format", "nubank_statement"),
                **(
                    {"invoice_month": preview["invoice_month"]}
                    if preview.get("invoice_month")
                    else {}
                ),
            },
            files={"file": (preview["filename"], preview["content"], "text/csv")},
        )
        if response is None:
            _api_offline_message()
            return
        if response.status_code not in (200, 201):
            _show_api_error(response)
            return
        result = response.json()
        st.success(
            f"Importação concluída. Novos movimentos: {result['imported_count']}; "
            f"já existentes: {result['duplicate_count']}."
        )
        st.session_state.pop("import_preview", None)
        st.session_state.pop("confirm_import_ack", None)


def render_review_page() -> None:
    st.title("Revisar movimentações")
    if _mode() == "demo":
        st.warning(
            "Demo Sandbox: classificações ficam na sessão e desaparecem ao sair do modo Demo."
        )
        _render_demo_review_controls()
        return
    _render_real_review()


def _render_demo_review_controls() -> None:
    transactions = _demo_transactions()
    categories = {row.category for row in transactions if row.category is not None}
    categories.update(st.session_state.get("demo_categories", []))
    _category_management(categories, demo=True)
    pending = [row for row in transactions if row.movement_type is MovementType.PENDING]
    only_uncategorized = st.session_state.pop("review_uncategorized_only", False)
    if only_uncategorized:
        pending = [
            row
            for row in transactions
            if row.movement_type is MovementType.EXPENSE and row.category is None
        ]
    if not pending:
        st.info("Não há movimentações sintéticas para revisar.")
        return
    row = st.selectbox(
        "Movimentação fictícia" if _mode() == "demo" else "Despesa sem categoria",
        pending,
        format_func=lambda item: (
            f"{item.occurred_on} · {item.description} · {format_brl(item.amount.minor_units)}"
        ),
        key="demo_pending_transaction",
    )
    kind_label = st.selectbox("Natureza confirmada", ("Despesa", "Entrada", "Transferência"))
    macro = micro = None
    if kind_label == "Despesa":
        macro, micro = _category_selectors(categories, "demo")
    if st.button("Aplicar somente nesta demonstração"):
        movement_type = {
            "Despesa": MovementType.EXPENSE,
            "Entrada": MovementType.INCOME,
            "Transferência": MovementType.TRANSFER,
        }[kind_label]
        try:
            st.session_state["demo_transactions"] = review_demo_transaction(
                transactions,
                row.transaction_id,
                movement_type=movement_type,
                macro=macro,
                micro=micro,
            )
        except ValueError as error:
            st.error(str(error))
            return
        st.success("Alteração aplicada somente à demonstração em memória.")
        st.rerun()


def _render_real_review() -> None:
    only_uncategorized = st.session_state.pop("review_uncategorized_only", False)
    view = (
        "Despesas sem categoria"
        if only_uncategorized
        else st.radio(
            "Mostrar",
            ("Pendentes", "Já revisadas", "Conciliar faturas", "Regras de classificação"),
            horizontal=True,
            key="review_view",
        )
    )
    if view == "Conciliar faturas":
        _render_invoice_reconciliation()
        return
    if view == "Regras de classificação":
        effective_rules = _review_rules()
        _render_rule_management(st.session_state.get("review_categories", set()), effective_rules)
        return
    st.header(
        "Revisar despesas sem categoria"
        if only_uncategorized
        else "Corrigir movimentações já revisadas"
        if view == "Já revisadas"
        else "Revisar movimentos pendentes"
    )
    historical_rules = _review_rules()
    categories = st.session_state.get("review_categories", set())
    _category_management(categories, demo=False)
    response = _api_get(
        "/transactions",
        **({} if only_uncategorized or view == "Já revisadas" else {"movement_type": "pending"}),
        **({"uncategorized_only": "true"} if only_uncategorized else {}),
    )
    if response is None:
        _api_offline_message()
        return
    if response.status_code != 200:
        st.error("Não foi possível carregar movimentos para revisão.")
        return
    rows = response.json()["transactions"]
    if view == "Já revisadas":
        _render_confirmed_corrections(
            [row for row in rows if row["movement_type"] != "pending"], categories
        )
        return
    if not rows:
        st.info("Nenhum movimento pendente para revisão.")
        return

    for row in rows:
        with st.expander(f"{row['occurred_on']} · {row['description']} · {row['source_key']}"):
            st.write(f"Valor: {format_brl(row['amount_minor_units'])}")
            st.write(f"Pessoa: {_person_label(row['person'])}")
            movement_label = st.selectbox(
                "Natureza confirmada",
                ("Despesa",) if only_uncategorized else ("Despesa", "Entrada", "Transferência"),
                key=f"movement-{row['source_key']}-{row['transaction_id']}",
            )
            movement_type = {
                "Despesa": "expense",
                "Entrada": "income",
                "Transferência": "transfer",
            }[movement_label]
            result = suggest_description(row["description"], historical_rules)
            suggested = result.suggested_category if movement_type == "expense" else None
            row_key = f"{row['source_key']}-{row['transaction_id']}"
            suggested_rule_key = f"suggested-rule-{row_key}"
            if movement_type == "expense" and result.status is CategorizationStatus.AMBIGUOUS:
                st.warning(
                    "Históricos discordam sobre esta descrição; escolha a categoria manualmente."
                )
            if suggested:
                st.info(
                    f"Sugestão: {_suggestion_label(row['description'], historical_rules)}. "
                    "Confira antes de salvar."
                )
                macro_key = f"macro-{row['source_key']}-{row['transaction_id']}"
                micro_key = f"micro-{row['source_key']}-{row['transaction_id']}"
                if st.button(
                    "Usar sugestão",
                    key=f"use-suggestion-{row['source_key']}-{row['transaction_id']}",
                ):
                    st.session_state[macro_key] = suggested.macro
                    st.session_state[micro_key] = suggested.micro
                    st.session_state[suggested_rule_key] = result.matched_rule_ids[0]
            macro = micro = None
            if movement_type == "expense":
                macro, micro = _category_selectors(
                    categories, f"{row['source_key']}-{row['transaction_id']}"
                )
            if st.button(
                "Confirmar natureza e categoria",
                key=f"confirm-type-{row['source_key']}-{row['transaction_id']}",
            ):
                if movement_type == "expense" and (not macro or not micro):
                    st.warning("Informe macro e micro categoria para confirmar um gasto.")
                    return
                path = f"/transactions/{row['source_key']}/{row['transaction_id']}"
                if only_uncategorized:
                    response = _api_post(
                        f"{path}/category",
                        json={
                            "confirmed": True,
                            "macro": macro,
                            "micro": micro,
                            "rule_id": _selected_rule_provenance(
                                st.session_state.get(suggested_rule_key),
                                result,
                                suggested,
                                macro,
                                micro,
                            ),
                        },
                    )
                else:
                    response = _api_post(
                        f"{path}/movement-type",
                        json={
                            "movement_type": movement_type,
                            "confirmed": True,
                            "macro": macro,
                            "micro": micro,
                            "rule_id": _selected_rule_provenance(
                                st.session_state.get(suggested_rule_key),
                                result,
                                suggested,
                                macro,
                                micro,
                            ),
                        },
                    )
                if response is not None and response.status_code == 200:
                    st.session_state.pop(suggested_rule_key, None)
                _show_action_result(response, "Natureza salva.")


def _selected_rule_provenance(selected_rule_id, result, suggested, macro, micro):
    if (
        selected_rule_id is not None
        and suggested is not None
        and selected_rule_id in result.matched_rule_ids
        and (macro, micro) == (suggested.macro, suggested.micro)
    ):
        return selected_rule_id
    return None


def _render_confirmed_corrections(rows: list[dict], categories: set[Category]) -> None:
    _render_purchase_kind_review(rows)
    st.caption(
        "Filtre e corrija uma movimentação por vez; os lançamentos originais são preservados."
    )
    months = sorted({row["occurred_on"][:7] for row in rows}, reverse=True)
    month = st.selectbox("Mês da movimentação", ("Todos", *months), key="correction-month")
    person = st.selectbox(
        "Pessoa da movimentação", ("Todos", *_person_map()), key="correction-person"
    )
    origin = st.selectbox(
        "Origem da movimentação",
        ("Todas", *sorted({row["source_key"] for row in rows})),
        key="correction-origin",
    )
    kind = st.selectbox(
        "Natureza atual",
        ("Todas", "Despesa", "Entrada", "Transferência"),
        key="correction-kind",
    )
    search = st.text_input("Buscar descrição da movimentação", key="correction-search").casefold()
    kind_code = {"Despesa": "expense", "Entrada": "income", "Transferência": "transfer"}
    filtered = [
        row
        for row in rows
        if (month == "Todos" or row["occurred_on"].startswith(month))
        and (person == "Todos" or row["person"] == _person_map()[person].value)
        and (origin == "Todas" or row["source_key"] == origin)
        and (kind == "Todas" or row["movement_type"] == kind_code[kind])
        and search in row["description"].casefold()
    ]
    st.caption(f"{len(filtered)} movimentação(ões) encontrada(s).")
    if not filtered:
        st.info("Nenhuma movimentação revisada com esses filtros.")
        return
    row = st.selectbox(
        "Movimentação já revisada",
        filtered,
        format_func=lambda item: (
            f"{item['occurred_on']} · {item['description']} · "
            f"{item['source_key']} · {format_brl(item['amount_minor_units'])}"
        ),
        key="correction-transaction",
    )
    row_key = f"{row['source_key']}-{row['transaction_id']}"
    snapshot_key = f"correction-snapshot-{row_key}"
    if st.button("Recarregar classificação", key=f"correct-reload-{row_key}"):
        for key in (
            snapshot_key,
            f"correct-movement-{row_key}",
            f"macro-correction-{row_key}",
            f"micro-correction-{row_key}",
            f"correct-ack-{row_key}",
        ):
            st.session_state.pop(key, None)
        st.rerun()
    snapshot = st.session_state.setdefault(
        snapshot_key, {"movement_type": row["movement_type"], "category": row["category"]}
    )
    current_type = snapshot["movement_type"]
    current_category = snapshot["category"]
    st.write(
        f"Valor original: {format_brl(row['amount_minor_units'])} · Data: {row['occurred_on']}"
    )
    if row["invoice_month"]:
        st.write(f"Competência da fatura: {row['invoice_month']}")
    st.write(
        f"Classificação atual: {current_type} · "
        f"{current_category['macro']} / {current_category['micro']}"
        if current_category
        else f"Classificação atual: {current_type} · Sem categoria"
    )
    movement_key = f"correct-movement-{row_key}"
    labels = {"expense": "Despesa", "income": "Entrada", "transfer": "Transferência"}
    st.session_state.setdefault(movement_key, labels[current_type])
    selected_kind = st.selectbox("Nova natureza", tuple(labels.values()), key=movement_key)
    movement_type = {label: code for code, label in labels.items()}[selected_kind]
    if (
        selected_kind == "Despesa"
        and current_type == "transfer"
        and (row.get("linked_invoice_id") is not None or "fatura" in row["description"].casefold())
    ):
        st.warning(
            "Se for pagamento da fatura, mantenha Transferência e vincule-o à fatura "
            "em Conciliar faturas. Classificá-lo como despesa pode duplicar as compras."
        )
    macro = micro = None
    if movement_type == "expense":
        macro_key = f"macro-correction-{row_key}"
        micro_key = f"micro-correction-{row_key}"
        if current_category:
            st.session_state.setdefault(macro_key, current_category["macro"])
            st.session_state.setdefault(micro_key, current_category["micro"])
        macro, micro = _category_selectors(categories, f"correction-{row_key}")
    old_spending = -row["amount_minor_units"] if current_type == "expense" else 0
    new_spending = -row["amount_minor_units"] if movement_type == "expense" else 0
    st.write(f"Variação do gasto no período: {format_brl(new_spending - old_spending)}")
    if (
        movement_type == "expense"
        and current_category
        and (macro, micro) != (current_category["macro"], current_category["micro"])
    ):
        st.caption("A correção também muda a distribuição por categoria.")
    reviews = _api_get(f"/transactions/{row['source_key']}/{row['transaction_id']}/reviews")
    if reviews is not None and reviews.status_code == 200:
        with st.expander("Histórico de revisões"):
            st.dataframe(reviews.json()["reviews"], hide_index=True)
    confirmed = st.checkbox("Confirmo esta correção", key=f"correct-ack-{row_key}")
    if st.button("Salvar correção", disabled=not confirmed, key=f"correct-save-{row_key}"):
        if movement_type == "expense" and (not macro or not micro):
            st.warning("Selecione macro e microcategoria antes de salvar a despesa.")
            return
        expected = current_category or {}
        response = _api_post(
            f"/transactions/{row['source_key']}/{row['transaction_id']}/correction",
            json={
                "expected_movement_type": current_type,
                "expected_macro": expected.get("macro"),
                "expected_micro": expected.get("micro"),
                "movement_type": movement_type,
                "macro": macro,
                "micro": micro,
                "confirmed": True,
            },
        )
        if response is not None and response.status_code == 200:
            for key in (
                snapshot_key,
                movement_key,
                f"macro-correction-{row_key}",
                f"micro-correction-{row_key}",
                f"correct-ack-{row_key}",
            ):
                st.session_state.pop(key, None)
        _show_action_result(response, "Classificação corrigida e registrada no histórico.")


def _render_purchase_kind_review(rows: list[dict]) -> None:
    with st.expander("Definir compra à vista ou parcela"):
        invoice_rows = [
            row
            for row in rows
            if row.get("invoice_id") is not None and row["movement_type"] == "expense"
        ]
        if not invoice_rows:
            st.info("Não há despesas de cartão confirmadas para definir.")
            return
        row = st.selectbox(
            "Compra do cartão",
            invoice_rows,
            format_func=lambda item: (
                f"{item['invoice_month']} · {item['occurred_on']} · {item['description']} "
                f"· {format_brl(item['amount_minor_units'])}"
            ),
            key="purchase-kind-row",
        )
        st.caption(
            "O CSV C6 pode ter parcelas alteradas por editor e o Nubank não traz campo "
            "separado; confira a fatura antes de decidir."
        )
        kinds = {"À vista": "single", "Parcela": "installment"}
        current = row.get("purchase_kind")
        suggestion = row.get("purchase_kind_suggestion")
        if suggestion and not current:
            st.caption("Sugestão do arquivo C6: à vista. Confira antes de confirmar.")
        key = f"{row['source_key']}-{row['transaction_id']}"
        selected = st.selectbox(
            "Tipo confirmado",
            tuple(kinds),
            index=(
                list(kinds.values()).index(current or suggestion)
                if (current or suggestion) in kinds.values()
                else None
            ),
            placeholder="Selecione",
            key=f"purchase-kind-selection-{key}",
        )
        confirmed = st.checkbox("Confirmo o tipo da compra", key=f"purchase-kind-confirm-{key}")
        if st.button("Salvar tipo da compra", disabled=not selected or not confirmed):
            response = _api_post(
                f"/transactions/{row['source_key']}/{row['transaction_id']}/purchase-kind",
                json={"kind": kinds[selected], "confirmed": True},
            )
            _show_action_result(response, "Tipo da compra registrado.")


def _render_invoice_reconciliation() -> None:
    invoices_response = _api_get("/invoices")
    transactions_response = _api_get("/transactions")
    if invoices_response is None or transactions_response is None:
        _api_offline_message()
        return
    if invoices_response.status_code != 200 or transactions_response.status_code != 200:
        st.error("Não foi possível carregar as faturas e movimentações.")
        return
    invoices = invoices_response.json()["invoices"]
    rows = transactions_response.json()["transactions"]
    if not invoices:
        st.info("Importe uma fatura e revise os lançamentos antes de conciliar pagamentos.")
        return
    invoice = st.selectbox(
        "Fatura para conciliar",
        invoices,
        format_func=lambda item: (
            f"{item['source_key']} · {item['invoice_month']} · "
            f"Soma bruta {format_brl(item['total_minor_units'])}"
        ),
        key="reconcile-invoice",
    )
    invoice_id = invoice["batch_id"]
    charges = [row for row in rows if row.get("invoice_id") == invoice_id]
    linked = [row for row in rows if row.get("linked_invoice_id") == invoice_id]
    difference = (
        format_brl(invoice["remaining_minor_units"])
        if invoice["remaining_minor_units"] is not None
        else "— (há pendências)"
    )
    st.write(
        f"Soma líquida bruta do CSV: {format_brl(invoice['total_minor_units'])} · "
        f"Despesas confirmadas: {format_brl(invoice['expense_minor_units'])} · "
        f"Pago vinculado: {format_brl(invoice['paid_minor_units'])} · "
        f"Diferença: {difference}"
    )
    if invoice["pending_count"]:
        st.warning(f"{invoice['pending_count']} lançamento(s) da fatura aguardam revisão.")
    by_category: dict[tuple[str, str], int] = {}
    for row in charges:
        if row["movement_type"] not in {"expense", "pending"}:
            continue
        key = (
            (row["category"]["macro"], row["category"]["micro"])
            if row["movement_type"] == "expense" and row["category"]
            else ("Revisar", "Pendente ou sem categoria")
        )
        by_category[key] = by_category.get(key, 0) - row["amount_minor_units"]
    st.subheader("Composição da fatura por categoria")
    st.table(
        [
            {"Macro": macro, "Micro": micro, "Valor líquido": format_brl(value)}
            for (macro, micro), value in sorted(by_category.items())
        ]
    )
    st.caption(
        "Esta composição é informativa. Pagamento parcial fica não distribuído "
        "na visão de caixa até existir uma regra de alocação definida."
    )
    if linked:
        st.subheader("Pagamentos vinculados")
        st.dataframe(
            [
                {
                    "Data": row["occurred_on"],
                    "Origem": row["source_key"],
                    "Descrição": row["description"],
                    "Valor": format_brl(-row["amount_minor_units"]),
                }
                for row in linked
            ],
            hide_index=True,
        )
        to_unlink = st.selectbox(
            "Pagamento para desvincular",
            linked,
            format_func=lambda item: (
                f"{item['occurred_on']} · {item['source_key']} · "
                f"{format_brl(-item['amount_minor_units'])}"
            ),
            key="reconcile-unlink-row",
        )
        if st.checkbox("Confirmo desvincular este pagamento", key="reconcile-unlink-confirm"):
            if st.button("Desvincular pagamento"):
                response = _api_delete(
                    f"/invoices/{invoice_id}/payments/{to_unlink['source_key']}/"
                    f"{to_unlink['transaction_id']}",
                    confirmed="true",
                )
                _show_action_result(response, "Vínculo removido.")
    candidates = [
        row
        for row in rows
        if row["source_kind"] == "bank_account"
        and row["movement_type"] == "transfer"
        and row["amount_minor_units"] < 0
        and row["person"] == invoice["person"]
        and row.get("linked_invoice_id") is None
    ]
    if not candidates:
        st.info(
            "Nenhuma saída bancária confirmada como Transferência está disponível. "
            "Revise a natureza do pagamento antes de vinculá-lo."
        )
        return
    payment = st.selectbox(
        "Pagamento bancário",
        candidates,
        format_func=lambda item: (
            f"{item['occurred_on']} · {item['source_key']} · {item['description']} · "
            f"{format_brl(-item['amount_minor_units'])}"
        ),
        key="reconcile-payment",
    )
    st.caption("Selecione e confira a fatura e a saída bancária: mesmo valor não prova relação.")
    confirmed = st.checkbox(
        "Confirmo o vínculo entre este pagamento e a fatura", key="reconcile-confirm"
    )
    if st.button("Vincular pagamento à fatura", disabled=not confirmed):
        response = _api_post(
            f"/invoices/{invoice_id}/payments",
            json={
                "source_key": payment["source_key"],
                "transaction_id": payment["transaction_id"],
                "confirmed": True,
            },
        )
        _show_action_result(response, "Pagamento vinculado à fatura.")


def _review_rules() -> list[CategorizationRule]:
    response = _api_get("/transactions", movement_type="expense")
    if response is None or response.status_code != 200:
        st.warning("Histórico da aplicação indisponível; sugestões desativadas.")
        return []
    transaction_rows = response.json()["transactions"]
    rules = [
        CategorizationRule("app-history", row["description"], Category(**row["category"]))
        for row in transaction_rows
        if row["category"] is not None
    ]
    saved_response = _api_get("/categorization-rules")
    saved_payload = []
    if saved_response is not None and saved_response.status_code == 200:
        saved_payload = saved_response.json()["rules"]
    st.session_state["saved_categorization_rules"] = saved_payload
    saved_rules = [
        CategorizationRule(
            row["rule_id"],
            row["description"],
            Category(row["macro"], row["micro"]),
            row["priority"],
        )
        for row in saved_payload
        if row["active"]
    ]
    categories = {Category(**row["category"]) for row in transaction_rows if row["category"]}
    categories.update(Category(row["macro"], row["micro"]) for row in saved_payload)
    catalog_response = _api_get("/categories")
    if catalog_response is not None and catalog_response.status_code == 200:
        categories.update(Category(**row) for row in catalog_response.json()["categories"])
    mapping_confirmed = st.checkbox(
        "Confirmo o mapeamento provisório: Tipo de Fluxo = macro, Fluxo = micro, "
        "Classificação = natureza; Observação contém a descrição para regra exata.",
        key="confirm_category_mapping",
    )
    workbook_path = _historical_workbook_path()
    if mapping_confirmed and workbook_path is None:
        st.warning(
            "Mapeamento confirmado, mas a planilha não está nos locais conhecidos "
            "data/historical/ ou data/reference/. Nenhum outro local será procurado."
        )
    elif mapping_confirmed and workbook_path is not None:
        try:
            loaded = load_expense_rules(
                workbook_path.read_bytes(),
                confirm_column_mapping=True,
            )
            categories.update(loaded.categories)
            excluded = set(loaded.excluded_descriptions)
            rules = [
                rule
                for rule in rules
                if " ".join(rule.description.casefold().split()) not in excluded
            ]
            rules.extend(loaded.rules)
            st.caption(f"Regras locais carregadas para esta sessão: {loaded.rule_count}.")
            if excluded:
                st.warning(
                    f"{len(excluded)} descrição(ões) com categoria incompleta ou conflitante "
                    "ficaram sem sugestão e precisam de revisão manual."
                )
                with st.expander("Linhas da planilha para revisar"):
                    st.dataframe(
                        [
                            {"Aba": "Entrada", "Linha": row, "Motivo": reason}
                            for row, reason in loaded.issue_rows
                        ],
                        hide_index=True,
                    )
            if loaded.skipped_without_description:
                st.caption(
                    f"{loaded.skipped_without_description} linha(s) sem descrição foram ignoradas."
                )
        except HistoricalRuleError as error:
            st.error(f"Planilha não carregada ({error.code}): {error.message}")
    st.session_state["review_categories"] = categories
    return [*rules, *saved_rules]


def _render_rule_management(
    categories: set[Category], effective_rules: list[CategorizationRule]
) -> None:
    response = _api_get("/categorization-rules")
    if response is None or response.status_code != 200:
        st.error("Não foi possível carregar as regras salvas.")
        return
    rules = response.json()["rules"]
    active_ids = {rule["rule_id"] for rule in rules if rule["active"]}
    by_description: dict[str, list[tuple[str, str, str, int]]] = {}
    for rule in effective_rules:
        if rule.rule_id.startswith("manual-") and rule.rule_id not in active_ids:
            continue
        key = " ".join(rule.description.casefold().split())
        by_description.setdefault(key, []).append(
            (rule.rule_id, rule.category.macro, rule.category.micro, rule.priority)
        )
    conflicts = []
    for description, matches in by_description.items():
        highest = max(rule[3] for rule in matches)
        winners = [rule for rule in matches if rule[3] == highest]
        if len({(rule[1], rule[2]) for rule in winners}) > 1:
            conflicts.append((description, highest, winners))
    if conflicts:
        st.warning(
            f"{len(conflicts)} descrição(ões) têm regras conflitantes na prioridade máxima; "
            "não recebem sugestão até você ajustar prioridades ou categorias."
        )
        with st.expander("Regras conflitantes"):
            st.dataframe(
                [
                    {
                        "Descrição": description,
                        "Prioridade": priority,
                        "Regra": rule[0],
                        "Categoria": f"{rule[1]} / {rule[2]}",
                    }
                    for description, priority, group in conflicts
                    for rule in group
                ],
                hide_index=True,
            )
    st.caption(
        "Maior prioridade vence. Empates com categorias diferentes não sugerem; "
        "confirme a precedência ajustando a prioridade."
    )
    with st.expander("Cadastrar regra", expanded=not rules):
        description = st.text_input("Descrição exata normalizada", key="new-rule-description")
        macro, micro = _category_selectors(categories, "new-rule")
        priority = st.number_input(
            "Prioridade (maior número vence)",
            min_value=-1000,
            max_value=1000,
            value=10,
            step=1,
            key="new-rule-priority",
        )
        confirmed = st.checkbox("Confirmo o cadastro desta regra", key="new-rule-confirm")
        if st.button(
            "Salvar regra",
            disabled=not description.strip() or not macro or not micro or not confirmed,
            key="new-rule-save",
        ):
            result = _api_post(
                "/categorization-rules",
                json={
                    "description": description,
                    "macro": macro,
                    "micro": micro,
                    "priority": priority,
                    "confirmed": True,
                },
            )
            if result is not None and result.status_code == 201:
                for key in ("new-rule-description", "new-rule-priority", "new-rule-confirm"):
                    st.session_state.pop(key, None)
            _show_action_result(result, "Regra cadastrada.")
    if not rules:
        st.info(
            "Ainda não há regras salvas. Regras da planilha ficam somente nesta sessão "
            "até serem cadastradas aqui."
        )
        return
    labels = {
        f"{rule['description']} · {rule['macro']} / {rule['micro']} · "
        f"prioridade {rule['priority']} · {'ativa' if rule['active'] else 'inativa'}": rule
        for rule in rules
    }
    label = st.selectbox("Regra salva", tuple(labels), key="saved-rule-choice")
    rule = labels[label]
    edit_id = rule["rule_id"]
    if st.session_state.get("editing-rule-id") != edit_id:
        st.session_state["editing-rule-id"] = edit_id
        st.session_state["edit-rule-description"] = rule["description"]
        st.session_state["edit-rule-macro"] = rule["macro"]
        st.session_state["edit-rule-micro"] = rule["micro"]
        st.session_state["edit-rule-priority"] = rule["priority"]
        st.session_state["edit-rule-active"] = rule["active"]
        st.session_state.pop("edit-rule-confirm", None)
    description = st.text_input("Descrição da regra", key="edit-rule-description")
    macro, micro = _category_selectors(categories, f"edit-{edit_id}")
    priority = st.number_input(
        "Prioridade", min_value=-1000, max_value=1000, step=1, key="edit-rule-priority"
    )
    active_value = st.checkbox("Regra ativa", key="edit-rule-active")
    confirmed = st.checkbox("Confirmo esta alteração", key="edit-rule-confirm")
    if st.button("Salvar alterações da regra", disabled=not confirmed or not macro or not micro):
        result = _api_put(
            f"/categorization-rules/{edit_id}",
            json={
                "description": description,
                "macro": macro,
                "micro": micro,
                "priority": priority,
                "active": active_value,
                "expected_updated_at": rule["updated_at"],
                "confirmed": True,
            },
        )
        if result is not None and result.status_code == 200:
            for key in (
                "editing-rule-id",
                "edit-rule-description",
                "edit-rule-macro",
                "edit-rule-micro",
                "edit-rule-priority",
                "edit-rule-active",
                "edit-rule-confirm",
            ):
                st.session_state.pop(key, None)
        _show_action_result(result, "Regra atualizada; alteração registrada no histórico.")
    history = _api_get(f"/categorization-rules/{edit_id}/history")
    if history is not None and history.status_code == 200:
        with st.expander("Histórico da regra"):
            st.dataframe(history.json()["history"], hide_index=True)


def _category_selectors(categories: set[Category], key: str) -> tuple[str | None, str | None]:
    macros = sorted({category.macro for category in categories})
    macro = st.selectbox(
        "Macro categoria", macros, index=None, placeholder="Selecione", key=f"macro-{key}"
    )
    micros = sorted({category.micro for category in categories if category.macro == macro})
    micro = st.selectbox(
        "Micro categoria", micros, index=None, placeholder="Selecione", key=f"micro-{key}"
    )
    return macro, micro


def _category_management(categories: set[Category], *, demo: bool) -> None:
    with st.expander("Cadastrar categoria"):
        macros_by_normalized = {}
        for category in sorted(categories, key=lambda item: (item.macro.casefold(), item.macro)):
            macros_by_normalized.setdefault(category.macro.casefold(), category.macro)
        macros = sorted(macros_by_normalized.values())
        macro_option = st.selectbox(
            "Macrocategoria cadastrada",
            ("Nova macrocategoria", *macros),
            key="new-category-existing-macro",
        )
        macro = (
            st.text_input("Nova macrocategoria", key="new-category-macro")
            if macro_option == "Nova macrocategoria"
            else macro_option
        )
        micro = st.text_input("Nova microcategoria", key="new-category-micro")

        def normalize(value):
            return " ".join(value.split()).casefold()

        macro, micro = " ".join(macro.split()), " ".join(micro.split())
        duplicate_macro = macro_option == "Nova macrocategoria" and any(
            normalize(existing) == normalize(macro) for existing in macros
        )
        exact = any(
            normalize(c.macro) == normalize(macro) and normalize(c.micro) == normalize(micro)
            for c in categories
        )
        names = (
            macros
            if macro_option == "Nova macrocategoria"
            else sorted({c.micro for c in categories if c.macro == macro})
        )
        similar = (
            sorted(
                set(
                    get_close_matches(
                        macro if macro_option == "Nova macrocategoria" else micro,
                        names,
                        cutoff=0.8,
                    )
                )
            )
            if macro and micro
            else []
        )
        if exact:
            st.warning("Essa categoria já existe.")
        if duplicate_macro:
            st.warning("Essa macrocategoria já existe. Selecione a grafia cadastrada acima.")
        if similar and not exact:
            st.warning("Nomes parecidos já existentes: " + ", ".join(similar))
        confirmed = st.checkbox("Confirmo o cadastro da categoria", key="new-category-confirm")
        if st.button(
            "Cadastrar",
            disabled=not macro or not micro or exact or duplicate_macro or not confirmed,
        ):
            if demo:
                st.session_state.setdefault("demo_categories", []).append(Category(macro, micro))
                st.rerun()
            else:
                response = _api_post(
                    "/categories", json={"macro": macro, "micro": micro, "confirmed": True}
                )
                _show_action_result(response, "Categoria cadastrada.")
    with st.expander("Excluir categoria cadastrada"):
        if demo:
            registered = [
                (category, sum(row.category == category for row in _demo_transactions()))
                for category in st.session_state.get("demo_categories", [])
            ]
        else:
            response = _api_get("/categories/registered")
            if response is None or response.status_code != 200:
                st.warning("Não foi possível carregar as categorias cadastradas.")
                return
            registered = [
                (Category(row["macro"], row["micro"]), row["usage_count"])
                for row in response.json()["categories"]
            ]
        if not registered:
            st.caption("Não há categorias cadastradas para excluir.")
            return
        labels = {
            f"{category.macro} / {category.micro} · em uso: {count}": (category, count)
            for category, count in registered
        }
        selected_label = st.selectbox("Categoria", tuple(labels), key="delete-category-choice")
        selected, usage_count = labels[selected_label]
        if usage_count:
            st.warning(
                f"A categoria está vinculada a {usage_count} movimentação(ões) "
                "e não pode ser excluída."
            )
        confirmed = st.checkbox(
            "Confirmo a exclusão desta categoria não utilizada", key="delete-category-confirm"
        )
        if st.button("Excluir categoria", disabled=bool(usage_count) or not confirmed):
            if demo:
                st.session_state["demo_categories"] = [
                    category
                    for category in st.session_state.get("demo_categories", [])
                    if category != selected
                ]
                st.rerun()
            else:
                try:
                    response = httpx.delete(
                        f"{_api_url()}/categories",
                        params={
                            "macro": selected.macro,
                            "micro": selected.micro,
                            "confirmed": "true",
                        },
                        timeout=10.0,
                    )
                except httpx.HTTPError:
                    response = None
                _show_action_result(response, "Categoria excluída.")


def _historical_workbook_path() -> Path | None:
    return next((path.resolve() for path in HISTORICAL_WORKBOOK_CANDIDATES if path.is_file()), None)


def _suggestion_label(description: str, rules: list[CategorizationRule]) -> str:
    result = suggest_description(description, rules)
    if result.status is CategorizationStatus.AMBIGUOUS:
        return "Conflito — revisar"
    if result.suggested_category is None:
        return "Sem sugestão"
    sources = []
    if "app-history" in result.matched_rule_ids:
        sources.append("aplicação")
    if any(rule_id.startswith("manual-") for rule_id in result.matched_rule_ids):
        sources.append("regra salva")
    if any(rule_id.startswith("history-") for rule_id in result.matched_rule_ids):
        sources.append("planilha")
    category = result.suggested_category
    return f"{category.macro} / {category.micro} ({' e '.join(sources)})"


def _show_action_result(response, success_message: str) -> None:
    if response is None:
        _api_offline_message()
    elif response.status_code in (200, 201):
        st.success(success_message)
        st.rerun()
    else:
        _show_api_error(response)


def _show_api_error(response) -> None:
    try:
        body = response.json()
    except ValueError:
        body = {}
    detail = body.get("detail") if isinstance(body, dict) else None
    st.error(str(detail) if detail else f"Pedido não concluído (HTTP {response.status_code}).")


def _safe_error(error: dict[str, object]) -> str:
    line = error.get("line_number")
    suffix = f" — linha {line}" if line is not None else ""
    return f"{error.get('message', 'Erro de validação')}{suffix}"


def _budget_amount_to_cents(value: str) -> int:
    text = value.strip()
    if not re.fullmatch(r"\d+(?:[,.]\d{1,2})?", text):
        raise ValueError("Use valor em reais, por exemplo 1250,00; sem separador de milhares.")
    amount = Money.from_decimal(Decimal(text.replace(",", ".")))
    if amount.minor_units <= 0:
        raise ValueError("O limite mensal deve ser positivo.")
    return amount.minor_units


def _budget_scope_label(budget: dict) -> str:
    parts = []
    if budget["person"]:
        parts.append(_person_label(budget["person"]))
    if budget["macro"] and budget["micro"]:
        parts.append(f"{budget['macro']} / {budget['micro']}")
    return " · ".join(parts) if parts else "Casa inteira"


def _budget_scope_fields(prefix: str, categories: set[Category], initial: dict | None = None):
    scopes = ("Casa inteira", "Pessoa", "Categoria", "Pessoa + categoria")
    if initial is None:
        scope_index = 0
    elif initial["person"] and initial["macro"]:
        scope_index = 3
    elif initial["person"]:
        scope_index = 1
    elif initial["macro"]:
        scope_index = 2
    else:
        scope_index = 0
    scope = st.selectbox("Aplicar orçamento a", scopes, index=scope_index, key=f"{prefix}-scope")
    person = None
    if scope in {"Pessoa", "Pessoa + categoria"}:
        person_labels = tuple(_person_map())
        initial_person = (
            _person_label(initial["person"]) if initial and initial["person"] else person_labels[0]
        )
        if initial is not None:
            st.session_state.setdefault(f"{prefix}-person", initial_person)
        person_label = st.selectbox(
            "Pessoa",
            person_labels,
            index=person_labels.index(initial_person),
            key=f"{prefix}-person",
        )
        person = _person_map()[person_label].value
    category = None
    if scope in {"Categoria", "Pessoa + categoria"}:
        macros = sorted({item.macro for item in categories})
        initial_macro = initial["macro"] if initial and initial["macro"] else None
        if initial_macro in macros:
            st.session_state.setdefault(f"{prefix}-macro", initial_macro)
        macro = st.selectbox(
            "Macrocategoria",
            macros,
            index=macros.index(initial_macro) if initial_macro in macros else None,
            placeholder="Selecione",
            key=f"{prefix}-macro",
        )
        micros = sorted({item.micro for item in categories if item.macro == macro})
        initial_micro = initial["micro"] if initial and initial["micro"] else None
        previous_macro_key = f"{prefix}-previous-macro"
        if st.session_state.get(previous_macro_key) != macro:
            st.session_state.pop(f"{prefix}-micro", None)
            st.session_state[previous_macro_key] = macro
        if initial_micro in micros:
            st.session_state.setdefault(f"{prefix}-micro", initial_micro)
        micro = st.selectbox(
            "Microcategoria",
            micros,
            index=micros.index(initial_micro) if initial_micro in micros else None,
            placeholder="Selecione",
            key=f"{prefix}-micro",
        )
        category = Category(macro, micro) if macro and micro else None
    return scope, person, category


def render_budget_page() -> None:
    st.title("Orçamentos mensais")
    if _mode() == "demo":
        st.info(
            "Orçamentos ficam associados aos dados locais. Selecione **Meus dados locais**; "
            "a Demo permanece descartável e não grava limites no SQLite."
        )
        return
    transactions = _real_transactions()
    if transactions is None:
        return
    categories = {row.category for row in transactions if row.category is not None}
    category_response = _api_get("/categories")
    if category_response is not None and category_response.status_code == 200:
        categories.update(Category(**row) for row in category_response.json()["categories"])
    month_day = st.date_input(
        "Mês do orçamento", value=date.today().replace(day=1), key="budget-month"
    )
    month = month_day.strftime("%Y-%m")
    response = _api_get("/budgets", month=month)
    if response is None or response.status_code != 200:
        st.error("Não foi possível carregar os orçamentos locais.")
        return
    budgets = response.json()["budgets"]
    with st.expander("Criar orçamento"):
        new_scope, person, category = _budget_scope_fields("budget-new", categories)
        amount_text = st.text_input(
            "Limite mensal (R$)", key="budget-amount-new", placeholder="1250,00"
        )
        confirmed = st.checkbox("Confirmo a criação deste orçamento", key="budget-confirm-new")
        amount_minor_units = None
        if amount_text:
            try:
                amount_minor_units = _budget_amount_to_cents(amount_text)
            except ValueError as error:
                st.warning(str(error))
        needs_category = new_scope in {"Categoria", "Pessoa + categoria"}
        ready = (
            amount_minor_units is not None
            and confirmed
            and (not needs_category or category is not None)
        )
        if st.button("Criar orçamento", disabled=not ready, key="budget-create"):
            scope = st.session_state["budget-new-scope"]
            person_value = person if scope in {"Pessoa", "Pessoa + categoria"} else None
            response = _api_post(
                "/budgets",
                json={
                    "month": month,
                    "person": person_value,
                    "macro": category.macro if category else None,
                    "micro": category.micro if category else None,
                    "amount_minor_units": amount_minor_units,
                    "confirmed": True,
                },
            )
            if response is not None and response.status_code == 201:
                for key in ("budget-amount-new", "budget-confirm-new"):
                    st.session_state.pop(key, None)
            _show_action_result(response, "Orçamento criado.")
    if not budgets:
        st.info(f"Nenhum orçamento cadastrado para {month}.")
    if budgets:
        rows = []
        for budget in budgets:
            kwargs = {
                "person": budget["person"],
                "macro": budget["macro"],
                "micro": budget["micro"],
            }
            purchase = budget_actual(transactions, month=month, view="purchase", **kwargs)
            cash = budget_actual(transactions, month=month, view="cash", **kwargs)
            remaining_purchase = budget["amount_minor_units"] - purchase.amount_minor_units
            remaining_cash = budget["amount_minor_units"] - cash.amount_minor_units
            rows.append(
                {
                    "Escopo": _budget_scope_label(budget),
                    "Estado": "Ativo" if budget["active"] else "Desativado",
                    "Limite": format_brl(budget["amount_minor_units"]),
                    "Realizado — compra": format_brl(purchase.amount_minor_units),
                    "Saldo — compra": format_brl(remaining_purchase),
                    "Realizado — caixa": format_brl(cash.amount_minor_units),
                    "Saldo — caixa": format_brl(remaining_cash),
                }
            )
        st.subheader(f"Limites e realizado — {month}")
        st.dataframe(rows, hide_index=True, width="stretch")
        pending_count = budget_actual(transactions, month=month, view="purchase").pending_count
        st.caption(
            f"Pendências fora do realizado: {pending_count}. "
            "Movimentos pendentes não são atribuídos "
            "a orçamentos por categoria."
        )
        st.caption(
            "Cada escopo é acompanhado separadamente; orçamentos sobrepostos não se somam. "
            "Meses independentes, sem carry-over. Pendências não entram no realizado."
        )
        overall_cash = budget_actual(transactions, month=month, view="cash")
        if overall_cash.unallocated_minor_units:
            st.warning(
                f"Pagamento de fatura ainda não distribuído por categoria: "
                f"{format_brl(overall_cash.unallocated_minor_units)}."
            )
    if not budgets:
        return
    with st.expander("Editar ou desativar orçamento"):
        labels = {
            f"{_budget_scope_label(row)} · {row['amount_minor_units']} centavos · "
            f"{'ativo' if row['active'] else 'inativo'}": row
            for row in budgets
        }
        label = st.selectbox("Orçamento", tuple(labels), key="budget-edit-choice")
        selected = labels[label]
        budget_id = selected["budget_id"]
        state_id_key = "budget-edit-state-id"
        if st.session_state.get(state_id_key) != budget_id:
            st.session_state[state_id_key] = budget_id
            st.session_state["budget-edit-month"] = date.fromisoformat(f"{selected['month']}-01")
            edit_scope = (
                "Pessoa + categoria"
                if selected["person"] and selected["macro"]
                else "Pessoa"
                if selected["person"]
                else "Categoria"
                if selected["macro"]
                else "Casa inteira"
            )
            st.session_state["budget-edit-scope"] = edit_scope
            if selected["person"]:
                st.session_state["budget-edit-person"] = _person_label(selected["person"])
            if selected["macro"]:
                st.session_state["budget-edit-macro"] = selected["macro"]
                st.session_state["budget-edit-micro"] = selected["micro"]
                st.session_state["budget-edit-previous-macro"] = selected["macro"]
            st.session_state["budget-edit-amount"] = format_minor_input(
                selected["amount_minor_units"]
            )
            st.session_state["budget-edit-active"] = selected["active"]
            st.session_state.pop("budget-edit-confirm", None)
        edit_month = st.date_input("Mês", key="budget-edit-month")
        edit_scope, edit_person, edit_category = _budget_scope_fields(
            "budget-edit", categories, initial=selected
        )
        edit_amount_text = st.text_input("Limite (R$)", key="budget-edit-amount")
        edit_active = st.checkbox("Orçamento ativo", key="budget-edit-active")
        edit_confirmed = st.checkbox("Confirmo esta alteração", key="budget-edit-confirm")
        try:
            edit_amount = _budget_amount_to_cents(edit_amount_text)
            valid_amount = True
        except ValueError as error:
            st.warning(str(error))
            edit_amount = 0
            valid_amount = False
        edit_needs_category = edit_scope in {"Categoria", "Pessoa + categoria"}
        if st.button(
            "Salvar orçamento",
            disabled=not edit_confirmed
            or not valid_amount
            or (edit_needs_category and edit_category is None),
        ):
            response = _api_put(
                f"/budgets/{budget_id}",
                json={
                    "month": edit_month.strftime("%Y-%m"),
                    "person": edit_person
                    if edit_scope in {"Pessoa", "Pessoa + categoria"}
                    else None,
                    "macro": edit_category.macro if edit_category else None,
                    "micro": edit_category.micro if edit_category else None,
                    "amount_minor_units": edit_amount,
                    "active": edit_active,
                    "expected_updated_at": selected["updated_at"],
                    "confirmed": True,
                },
            )
            _show_action_result(response, "Orçamento atualizado.")


def format_minor_input(amount_minor_units: int) -> str:
    whole, cents = divmod(amount_minor_units, 100)
    return f"{whole},{cents:02d}"


def _person_label(person: str) -> str:
    return {"self": "Iury", "spouse": "Ana Clara", "shared": "Compartilhado"}.get(
        person, "Desconhecido"
    )
