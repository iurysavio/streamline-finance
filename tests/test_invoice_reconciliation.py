"""Synthetic card payments and two views; never use a user's local database."""

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from streamline_finance.api import create_app
from streamline_finance.domain import Money, MovementType, Person, SourceKind, Transaction
from streamline_finance.storage import FinanceRepository
from streamline_finance.ui_summary import (
    build_spending_summary,
    build_spending_trend,
    cash_flow_transactions,
    purchase_view_transactions,
)

CARD = (
    "Data de Compra;Nome no Cartão;Final do Cartão;Categoria;Descrição;Parcela;"
    "Valor (em US$);Cotação (em R$);Valor (em R$)\n"
    "25/08/2026;Pessoa Teste;0000;Casa;Compra à vista fictícia;Única;0.00;0.00;30.00\n"
    "15/07/2026;Pessoa Teste;0000;Lazer;Parcela fictícia;01/dez;0.00;0.00;20.00\n"
).encode()
BANK = (
    "Data,Valor,Identificador,Descrição\n05/10/2026,-50.00,payment-test,PAGAMENTO FATURA FICTICIA\n"
).encode()


def imported(client, bank=BANK, card=CARD):
    result = client.post(
        "/imports/confirm",
        data={
            "source_key": "card-test",
            "source_kind": "credit_card",
            "person": "self",
            "import_format": "c6_invoice",
            "invoice_month": "2026-09",
            "confirmed": "true",
        },
        files={"file": ("card.csv", card, "text/csv")},
    )
    assert result.status_code == 201
    assert (
        client.post(
            "/imports/confirm",
            data={"source_key": "bank-test", "person": "self", "confirmed": "true"},
            files={"file": ("bank.csv", bank, "text/csv")},
        ).status_code
        == 201
    )
    invoice = client.get("/invoices").json()["invoices"][0]
    purchases = [
        row
        for row in client.get("/transactions").json()["transactions"]
        if row["source_key"] == "card-test"
    ]
    assert sorted(
        row["purchase_kind_suggestion"] for row in purchases if row["purchase_kind_suggestion"]
    ) == ["single"]
    assert all(row["purchase_kind"] is None for row in purchases)
    for row in purchases:
        assert (
            client.post(
                f"/transactions/card-test/{row['transaction_id']}/movement-type",
                json={
                    "movement_type": "expense",
                    "macro": "Casa" if "vista" in row["description"] else "Lazer",
                    "micro": "Exemplo",
                    "confirmed": True,
                },
            ).status_code
            == 200
        )
    assert (
        client.post(
            "/transactions/bank-test/payment-test/movement-type",
            json={"movement_type": "transfer", "confirmed": True},
        ).status_code
        == 200
    )
    return invoice, purchases


def test_full_payment_links_invoice_and_explains_cash_by_category(tmp_path):
    with FinanceRepository(tmp_path / "db" / "finance.sqlite3") as repository:
        with TestClient(create_app(repository=repository)) as client:
            invoice, purchases = imported(client)
            invoice_id = invoice["batch_id"]
            path = f"/invoices/{invoice_id}/payments"
            request = {
                "source_key": "bank-test",
                "transaction_id": "payment-test",
                "confirmed": True,
            }
            assert client.post(path, json={**request, "confirmed": False}).status_code == 409
            assert client.post(path, json=request).status_code == 200
            assert client.post(path, json=request).status_code == 409
            assert client.get("/invoices").json()["invoices"][0]["paid_minor_units"] == 5000
            assert (
                client.get(
                    "/reports/monthly-spending", params={"month": "2026-08", "view": "purchase"}
                ).json()["total_minor_units"]
                == 0
            )
            for row in purchases:
                kind = "single" if "vista" in row["description"] else "installment"
                result = client.post(
                    f"/transactions/card-test/{row['transaction_id']}/purchase-kind",
                    json={"kind": kind, "confirmed": True},
                )
                assert result.status_code == 200
            rows = repository.list_transactions()
            purchases_view = purchase_view_transactions(rows)
            assert build_spending_summary(purchases_view, month="2026-08").total_minor_units == 3000
            assert build_spending_summary(purchases_view, month="2026-09").total_minor_units == 2000
            assert build_spending_summary(purchases_view, month="2026-10").total_minor_units == 0
            cash = cash_flow_transactions(rows)
            october = build_spending_summary(cash, month="2026-10")
            assert october.total_minor_units == 5000
            assert october.by_category == {("Casa", "Exemplo"): 3000, ("Lazer", "Exemplo"): 2000}
            assert (
                client.get(
                    "/reports/monthly-spending", params={"month": "2026-08", "view": "purchase"}
                ).json()["total_minor_units"]
                == 3000
            )
            assert client.get(
                "/reports/monthly-spending", params={"month": "2026-10", "view": "cash"}
            ).json()["by_category"] == [
                {
                    "macro": "Casa",
                    "micro": "Exemplo",
                    "amount_minor_units": 3000,
                    "formatted_brl": "R$ 30,00",
                },
                {
                    "macro": "Lazer",
                    "micro": "Exemplo",
                    "amount_minor_units": 2000,
                    "formatted_brl": "R$ 20,00",
                },
            ]
            comparison = client.get(
                "/reports/period-comparison",
                params={"start": "2026-09-15", "end": "2026-09-20", "view": "purchase"},
            ).json()
            assert comparison["current_start"] == "2026-09-01"
            assert comparison["current_end"] == "2026-09-30"
            assert comparison["previous_start"] == "2026-08-01"
            assert comparison["previous_total_minor_units"] == 3000
            assert comparison["current_total_minor_units"] == 2000
            assert all(row.occurred_on == date(2026, 10, 5) for row in cash)
            assert {row.purchase_on for row in cash} == {date(2026, 7, 15), date(2026, 8, 25)}
            assert all(row.invoice_month is None for row in cash)
            assert (
                client.get("/transactions/bank-test/payment-test/reviews").json()["reviews"][-1][
                    "new_value"
                ]
                == f"invoice:{invoice_id}"
            )
            assert (
                client.delete(
                    path + "/bank-test/payment-test", params={"confirmed": "true"}
                ).status_code
                == 200
            )
            assert (
                build_spending_summary(
                    cash_flow_transactions(repository.list_transactions()), month="2026-10"
                ).total_minor_units
                == 0
            )


def test_partial_payments_remain_unallocated_and_cannot_be_spent_twice(tmp_path):
    partial_bank = BANK.replace(b"-50.00", b"-30.00")
    with FinanceRepository(tmp_path / "db" / "finance.sqlite3") as repository:
        with TestClient(create_app(repository=repository)) as client:
            invoice, _ = imported(client, partial_bank)
            # A second payment is imported as a separate synthetic file.
            assert (
                client.post(
                    "/imports/confirm",
                    data={"source_key": "bank-test", "person": "self", "confirmed": "true"},
                    files={
                        "file": (
                            "second.csv",
                            (
                                "Data,Valor,Identificador,Descrição\n"
                                "05/11/2026,-20.00,payment-two,OUTRO PAGAMENTO FATURA FICTICIA\n"
                            ).encode(),
                            "text/csv",
                        )
                    },
                ).status_code
                == 201
            )
            assert (
                client.post(
                    "/transactions/bank-test/payment-two/movement-type",
                    json={"movement_type": "transfer", "confirmed": True},
                ).status_code
                == 200
            )
            link = f"/invoices/{invoice['batch_id']}/payments"
            for transaction_id in ("payment-test", "payment-two"):
                assert (
                    client.post(
                        link,
                        json={
                            "source_key": "bank-test",
                            "transaction_id": transaction_id,
                            "confirmed": True,
                        },
                    ).status_code
                    == 200
                )
            cash = cash_flow_transactions(repository.list_transactions())
            assert build_spending_summary(cash, month="2026-10").by_category == {
                ("Fatura", "Pagamento não distribuído"): 3000
            }
            assert build_spending_summary(cash, month="2026-11").by_category == {
                ("Fatura", "Pagamento não distribuído"): 2000
            }
            assert client.get("/invoices").json()["invoices"][0]["remaining_minor_units"] == 0
            assert (
                client.get(
                    "/reports/monthly-spending", params={"month": "2026-10", "view": "cash"}
                ).json()["total_minor_units"]
                == 3000
            )


def test_refund_offsets_exact_cents_and_incomplete_invoice_cannot_fake_categories(tmp_path):
    credit = (
        "17/09/2026;Pessoa Teste;0000;Lazer;Estorno fictício;Única;0.00;0.00;-2.34\n"
    ).encode()
    with FinanceRepository(tmp_path / "db" / "finance.sqlite3") as repository:
        with TestClient(create_app(repository=repository)) as client:
            invoice, purchases = imported(client, BANK.replace(b"-50.00", b"-47.66"), CARD + credit)
            assert (
                client.post(
                    f"/invoices/{invoice['batch_id']}/payments",
                    json={
                        "source_key": "bank-test",
                        "transaction_id": "payment-test",
                        "confirmed": True,
                    },
                ).status_code
                == 200
            )
            cash = cash_flow_transactions(repository.list_transactions())
            assert build_spending_summary(cash, month="2026-10").by_category == {
                ("Casa", "Exemplo"): 3000,
                ("Lazer", "Exemplo"): 1766,
            }
            first = next(row for row in purchases if "vista" in row["description"])
            assert (
                client.post(
                    f"/transactions/card-test/{first['transaction_id']}/correction",
                    json={
                        "expected_movement_type": "expense",
                        "expected_macro": "Casa",
                        "expected_micro": "Exemplo",
                        "movement_type": "transfer",
                        "confirmed": True,
                    },
                ).status_code
                == 200
            )
            cash = cash_flow_transactions(repository.list_transactions())
            assert build_spending_summary(cash, month="2026-10").by_category == {
                ("Fatura", "Pagamento não distribuído"): 4766
            }


def test_card_payment_row_does_not_erase_invoice_categories_or_cash_payment(tmp_path):
    card_with_payment = (
        CARD
        + (
            "06/10/2026;Pessoa Teste;0000;Pagamento;Liquidação fictícia;Única;0.00;0.00;-50.00\n"
        ).encode()
    )
    with FinanceRepository(tmp_path / "db" / "finance.sqlite3") as repository:
        with TestClient(create_app(repository=repository)) as client:
            result = client.post(
                "/imports/confirm",
                data={
                    "source_key": "card-test",
                    "source_kind": "credit_card",
                    "person": "self",
                    "import_format": "c6_invoice",
                    "invoice_month": "2026-09",
                    "confirmed": "true",
                },
                files={"file": ("card.csv", card_with_payment, "text/csv")},
            )
            assert result.status_code == 201
            client.post(
                "/imports/confirm",
                data={"source_key": "bank-test", "person": "self", "confirmed": "true"},
                files={"file": ("bank.csv", BANK, "text/csv")},
            )
            charges = client.get("/transactions", params={"source_key": "card-test"}).json()[
                "transactions"
            ]
            for row in charges:
                kind = "transfer" if "Liquidação" in row["description"] else "expense"
                payload = {"movement_type": kind, "confirmed": True}
                if kind == "expense":
                    payload.update(
                        macro="Casa" if "vista" in row["description"] else "Lazer", micro="Exemplo"
                    )
                assert (
                    client.post(
                        f"/transactions/card-test/{row['transaction_id']}/movement-type",
                        json=payload,
                    ).status_code
                    == 200
                )
            client.post(
                "/transactions/bank-test/payment-test/movement-type",
                json={"movement_type": "transfer", "confirmed": True},
            )
            invoice = client.get("/invoices").json()["invoices"][0]
            assert invoice["total_minor_units"] == 0  # Raw CSV includes the card-side settlement.
            assert invoice["expense_minor_units"] == 5000
            assert invoice["pending_count"] == 0
            assert (
                client.post(
                    f"/invoices/{invoice['batch_id']}/payments",
                    json={
                        "source_key": "bank-test",
                        "transaction_id": "payment-test",
                        "confirmed": True,
                    },
                ).status_code
                == 200
            )
            assert build_spending_summary(
                cash_flow_transactions(repository.list_transactions()), month="2026-10"
            ).by_category == {("Casa", "Exemplo"): 3000, ("Lazer", "Exemplo"): 2000}


def test_link_requires_bank_transfer_same_person_and_stays_auditable(tmp_path):
    with FinanceRepository(tmp_path / "db" / "finance.sqlite3") as repository:
        with TestClient(create_app(repository=repository)) as client:
            invoice, _ = imported(client)
            path = f"/invoices/{invoice['batch_id']}/payments"
            body = {"source_key": "bank-test", "transaction_id": "payment-test", "confirmed": True}
            # A payment already classified as an expense is not silently changed to a transfer.
            client.post(
                "/transactions/bank-test/payment-test/correction",
                json={
                    "expected_movement_type": "transfer",
                    "movement_type": "expense",
                    "macro": "Casa",
                    "micro": "Geral",
                    "confirmed": True,
                },
            )
            assert client.post(path, json=body).status_code == 409
            client.post(
                "/transactions/bank-test/payment-test/correction",
                json={
                    "expected_movement_type": "expense",
                    "expected_macro": "Casa",
                    "expected_micro": "Geral",
                    "movement_type": "transfer",
                    "confirmed": True,
                },
            )
            assert client.post(path, json=body).status_code == 200
            assert (
                client.post(
                    "/transactions/bank-test/payment-test/correction",
                    json={
                        "expected_movement_type": "transfer",
                        "movement_type": "expense",
                        "macro": "Casa",
                        "micro": "Geral",
                        "confirmed": True,
                    },
                ).status_code
                == 409
            )
            assert client.delete(path + "/bank-test/payment-test").status_code == 409
            assert client.get("/invoices").json()["invoices"][0]["paid_minor_units"] == 5000
            other = BANK.replace(b"payment-test", b"other-payment")
            assert (
                client.post(
                    "/imports/confirm",
                    data={"source_key": "other-account", "person": "spouse", "confirmed": "true"},
                    files={"file": ("other.csv", other, "text/csv")},
                ).status_code
                == 201
            )
            client.post(
                "/transactions/other-account/other-payment/movement-type",
                json={"movement_type": "transfer", "confirmed": True},
            )
            assert (
                client.post(
                    path,
                    json={
                        "source_key": "other-account",
                        "transaction_id": "other-payment",
                        "confirmed": True,
                    },
                ).status_code
                == 409
            )
            assert client.get("/invoices").headers["cache-control"] == "no-store"
            assert (
                client.post(
                    "/transactions/bank-test/payment-test/purchase-kind",
                    json={"kind": "single", "confirmed": True},
                ).status_code
                == 409
            )


def test_streamlit_reconciliation_and_cash_headline_use_isolated_http_api(tmp_path, monkeypatch):
    import httpx2
    import plotly.graph_objects as go

    from streamline_finance import ui_pages

    charts = []
    monkeypatch.setattr(ui_pages.st, "plotly_chart", lambda chart, **kwargs: charts.append(chart))

    with FinanceRepository(tmp_path / "db" / "finance.sqlite3") as repository:
        with TestClient(create_app(repository=repository)) as client:
            imported(client)
            monkeypatch.setattr(
                httpx2,
                "get",
                lambda url, **kwargs: client.get(
                    url.removeprefix("http://127.0.0.1:8000"), params=kwargs.get("params")
                ),
            )
            monkeypatch.setattr(
                httpx2,
                "post",
                lambda url, **kwargs: client.post(
                    url.removeprefix("http://127.0.0.1:8000"),
                    json=kwargs.get("json"),
                    data=kwargs.get("data"),
                    files=kwargs.get("files"),
                ),
            )
            app = AppTest.from_file(
                Path(__file__).resolve().parents[1] / "app.py", default_timeout=15
            ).run()
            app.radio(key="data_mode_label").set_value("Meus dados locais").run()
            app.switch_page("pages/3_Revisar.py").run()
            app.radio(key="review_view").set_value("Conciliar faturas").run()
            assert not app.exception
            assert any(item.value == "Composição da fatura por categoria" for item in app.subheader)
            app.checkbox(key="reconcile-confirm").check().run()
            next(
                button for button in app.button if button.label == "Vincular pagamento à fatura"
            ).click().run()
            assert not app.exception
            assert client.get("/invoices").json()["invoices"][0]["paid_minor_units"] == 5000
            app.switch_page("pages/1_Análise.py").run()
            app.radio(key="data_mode_label").set_value("Meus dados locais").run()
            app.radio(key="analysis_view").set_value("Fluxo de caixa").run()
            app.date_input(key="analysis_date_range").set_value(
                (date(2026, 10, 1), date(2026, 10, 31))
            ).run()
            assert not app.exception
            assert any(
                metric.label == "Saídas de caixa" and metric.value == "R$ 50,00"
                for metric in app.metric
            )
            assert not app.table
            app.selectbox(key="analysis_macro_filter").select("Lazer").run()
            app.selectbox(key="analysis_micro_filter").select("Exemplo").run()
            assert any(
                metric.label == "Saídas de caixa" and metric.value == "R$ 20,00"
                for metric in app.metric
            )
            assert set(app.dataframe[0].value["Macro"]) == {"Lazer"}
            assert set(app.dataframe[0].value["Micro"]) == {"Exemplo"}
            app.selectbox(key="analysis_dimension").select("Macrocategoria").run()
            trend = next(
                chart
                for chart in reversed(charts)
                if isinstance(chart, go.Figure)
                and any(trace.name == "Lazer" for trace in chart.data)
            )
            assert {trace.name for trace in trend.data} == {"Lazer"}
            app.selectbox(key="analysis_macro_filter").select("Todas").run()
            app.selectbox(key="analysis_micro_filter").select("Todas").run()
            app.radio(key="analysis_view").set_value("Gastos por compra").run()
            app.date_input(key="analysis_date_range").set_value(
                (date(2026, 9, 1), date(2026, 9, 30))
            ).run()
            app.radio(key="analysis_granularity").set_value("Dia a dia").run()
            assert any("Parcelas/lançamentos sem dia" in item.value for item in app.caption)
            next(button for button in app.button if button.label == "Ver mês a mês").click().run()
            assert app.radio(key="analysis_granularity").value == "Mês a mês"
            app.switch_page("pages/3_Revisar.py").run()
            app.radio(key="data_mode_label").set_value("Meus dados locais").run()
            app.radio(key="review_view").set_value("Já revisadas").run()
            selected = app.selectbox(key="purchase-kind-row").value
            key = f"{selected['source_key']}-{selected['transaction_id']}"
            app.selectbox(key=f"purchase-kind-selection-{key}").select("Parcela").run()
            app.checkbox(key=f"purchase-kind-confirm-{key}").check().run()
            next(
                button for button in app.button if button.label == "Salvar tipo da compra"
            ).click().run()
            assert not app.exception
            assert (
                client.get(f"/transactions/card-test/{selected['transaction_id']}").json()[
                    "purchase_kind"
                ]
                == "installment"
            )


def test_reopening_database_adds_reconciliation_tables_without_changing_transactions(tmp_path):
    database = tmp_path / "db" / "finance.sqlite3"
    with FinanceRepository(database) as repository:
        with TestClient(create_app(repository=repository)) as client:
            imported(client)
        before = repository.list_transactions()
        repository._connection.execute("DROP TABLE invoice_payments")
        repository._connection.execute("DROP TABLE invoice_purchase_kind")
        repository._connection.commit()
    with FinanceRepository(database) as repository:
        assert repository.list_transactions() == before
        assert (
            repository._connection.execute("SELECT COUNT(*) FROM invoice_payments").fetchone()[0]
            == 0
        )
        assert (
            repository._connection.execute("SELECT COUNT(*) FROM invoice_purchase_kind").fetchone()[
                0
            ]
            == 0
        )


def test_demo_cash_view_has_synthetic_bank_spending_only():
    from streamline_finance.demo_data import make_demo_transactions

    rows = make_demo_transactions()
    cash = cash_flow_transactions(rows)
    assert any(row.movement_type.value == "expense" for row in cash)
    assert all(row.source_kind.value == "bank_account" for row in cash)
    start = date.today().replace(day=1)
    end = date.today().replace(day=28)

    def total(items):
        return sum(
            point.amount_minor_units
            for point in build_spending_trend(
                items, start=start, end=end, granularity="month", dimension="total"
            )
        )

    assert 0 < total(cash) < total(rows)


def test_purchase_view_flags_confirmed_unlinked_bank_invoice_payment():
    from streamline_finance.ui_pages import suspected_card_payment_expenses

    payment = Transaction(
        "synthetic-payment",
        "Pagamento fatura cartão fictício",
        Money(-5000),
        MovementType.EXPENSE,
        Person.SELF,
        date(2026, 9, 5),
        source_key="bank-test",
        source_kind=SourceKind.BANK_ACCOUNT,
    )
    linked_as_transfer = Transaction(
        "synthetic-linked",
        "Pagamento fatura cartão fictício",
        Money(-5000),
        MovementType.TRANSFER,
        Person.SELF,
        date(2026, 9, 5),
        source_key="bank-test",
        source_kind=SourceKind.BANK_ACCOUNT,
    )
    assert suspected_card_payment_expenses(
        [payment, linked_as_transfer], start=date(2026, 9, 1), end=date(2026, 9, 30)
    ) == (payment,)


def test_reimport_preserves_payment_link_and_purchase_kind_after_reopen(tmp_path):
    database = tmp_path / "db" / "finance.sqlite3"
    with FinanceRepository(database) as repository:
        with TestClient(create_app(repository=repository)) as client:
            invoice, purchases = imported(client)
            assert (
                client.post(
                    f"/invoices/{invoice['batch_id']}/payments",
                    json={
                        "source_key": "bank-test",
                        "transaction_id": "payment-test",
                        "confirmed": True,
                    },
                ).status_code
                == 200
            )
            first = next(row for row in purchases if "vista" in row["description"])
            assert (
                client.post(
                    f"/transactions/card-test/{first['transaction_id']}/purchase-kind",
                    json={"kind": "single", "confirmed": True},
                ).status_code
                == 200
            )
    with FinanceRepository(database) as repository:
        with TestClient(create_app(repository=repository)) as client:
            assert (
                client.get("/transactions/bank-test/payment-test").json()["linked_invoice_id"]
                == invoice["batch_id"]
            )
            assert (
                client.get(f"/transactions/card-test/{first['transaction_id']}").json()[
                    "purchase_kind"
                ]
                == "single"
            )
            assert (
                client.post(
                    "/imports/confirm",
                    data={
                        "source_key": "card-test",
                        "person": "self",
                        "source_kind": "credit_card",
                        "import_format": "c6_invoice",
                        "invoice_month": "2026-09",
                        "confirmed": "true",
                    },
                    files={"file": ("card.csv", CARD, "text/csv")},
                ).json()["already_imported"]
                is True
            )
            assert (
                build_spending_summary(
                    cash_flow_transactions(repository.list_transactions()), month="2026-10"
                ).total_minor_units
                == 5000
            )
