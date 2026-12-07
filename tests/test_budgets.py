from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from streamline_finance.api import create_app
from streamline_finance.domain import Category, MovementType, Person, SourceKind
from streamline_finance.importers.nubank import preview_nubank_csv
from streamline_finance.storage import FinanceRepository, StoredTransaction
from streamline_finance.ui_summary import budget_actual


def test_budget_views_distinguish_purchase_and_payment_month_without_float():
    rows = (
        tx(
            "single",
            -3000,
            MovementType.EXPENSE,
            date(2026, 8, 25),
            category=Category("Casa", "Mercado"),
            source=SourceKind.CREDIT_CARD,
            invoice_month="2026-09",
            invoice_id=4,
            purchase_kind="single",
        ),
        tx(
            "installment",
            -2000,
            MovementType.EXPENSE,
            date(2026, 7, 15),
            category=Category("Lazer", "Delivery"),
            source=SourceKind.CREDIT_CARD,
            invoice_month="2026-09",
            invoice_id=4,
            purchase_kind="installment",
        ),
        tx(
            "payment",
            -5000,
            MovementType.TRANSFER,
            date(2026, 10, 5),
            source=SourceKind.BANK_ACCOUNT,
            linked_invoice_id=4,
        ),
    )
    purchase_aug = budget_actual(rows, month="2026-08", view="purchase")
    purchase_sep = budget_actual(rows, month="2026-09", view="purchase")
    purchase_oct = budget_actual(rows, month="2026-10", view="purchase")
    cash_sep = budget_actual(rows, month="2026-09", view="cash")
    cash_oct = budget_actual(rows, month="2026-10", view="cash")

    assert purchase_aug.amount_minor_units == 3000
    assert purchase_sep.amount_minor_units == 2000
    assert purchase_oct.amount_minor_units == 0
    assert cash_sep.amount_minor_units == 0
    assert cash_oct.amount_minor_units == 5000
    assert cash_oct.by_category == {("Casa", "Mercado"): 3000, ("Lazer", "Delivery"): 2000}


def test_budget_scopes_refunds_pending_and_unallocated_cash_are_explicit():
    rows = (
        tx(
            "purchase",
            -10000,
            MovementType.EXPENSE,
            date(2026, 9, 5),
            category=Category("Casa", "Mercado"),
        ),
        tx(
            "refund",
            1500,
            MovementType.EXPENSE,
            date(2026, 9, 6),
            category=Category("Casa", "Mercado"),
        ),
        tx(
            "other-person",
            -9000,
            MovementType.EXPENSE,
            date(2026, 9, 7),
            person=Person.SPOUSE,
            category=Category("Casa", "Mercado"),
        ),
        tx("pending", -3000, MovementType.PENDING, date(2026, 9, 8), person=Person.SELF),
        tx("income", 50000, MovementType.INCOME, date(2026, 9, 9)),
        tx("transfer", -20000, MovementType.TRANSFER, date(2026, 9, 10)),
    )
    actual = budget_actual(
        rows, month="2026-09", view="purchase", person="self", macro="Casa", micro="Mercado"
    )
    assert actual.amount_minor_units == 8500
    assert actual.pending_count == 1
    assert (
        budget_actual(
            rows, month="2026-09", view="purchase", macro="Casa", micro="Mercado"
        ).amount_minor_units
        == 17500
    )

    unallocated = tx(
        "partial-payment",
        -4000,
        MovementType.TRANSFER,
        date(2026, 10, 4),
        source=SourceKind.BANK_ACCOUNT,
        linked_invoice_id=7,
    )
    cash = budget_actual((unallocated,), month="2026-10", view="cash")
    assert cash.amount_minor_units == 4000
    assert cash.unallocated_minor_units == 4000
    assert (
        budget_actual(
            (unallocated,), month="2026-10", view="cash", macro="Casa", micro="Mercado"
        ).amount_minor_units
        == 0
    )


def test_monthly_budgets_persist_edit_deactivate_and_reject_overlap(tmp_path):
    database = tmp_path / "data" / "db" / "finance.sqlite3"
    with FinanceRepository(database) as repository:
        household = repository.add_budget(
            month="2026-09",
            person=None,
            category=None,
            amount_minor_units=100000,
            confirm=True,
        )
        with pytest.raises(ValueError, match="scope"):
            repository.add_budget(
                month="2026-09",
                person=None,
                category=None,
                amount_minor_units=120000,
                confirm=True,
            )
        person_category = repository.add_budget(
            month="2026-09",
            person=Person.SELF,
            category=Category("Casa", "Mercado"),
            amount_minor_units=25000,
            confirm=True,
        )
        changed = repository.update_budget(
            household.budget_id,
            month="2026-09",
            person=None,
            category=None,
            amount_minor_units=90000,
            active=True,
            expected_updated_at=household.updated_at,
            confirm=True,
        )
        with pytest.raises(ValueError, match="changed"):
            repository.update_budget(
                household.budget_id,
                month="2026-09",
                person=None,
                category=None,
                amount_minor_units=80000,
                active=True,
                expected_updated_at=household.updated_at,
                confirm=True,
            )
        repository.update_budget(
            household.budget_id,
            month="2026-09",
            person=None,
            category=None,
            amount_minor_units=90000,
            active=False,
            expected_updated_at=changed.updated_at,
            confirm=True,
        )
        replacement = repository.add_budget(
            month="2026-09",
            person=None,
            category=None,
            amount_minor_units=80000,
            confirm=True,
        )
        assert replacement.active and person_category.active
    with FinanceRepository(database) as repository:
        assert {
            (budget.budget_id, budget.active) for budget in repository.list_budgets(month="2026-09")
        } == {
            (replacement.budget_id, True),
            (person_category.budget_id, True),
            (household.budget_id, False),
        }


@pytest.mark.parametrize(
    ("month", "amount", "person", "category"),
    [
        ("2026-13", 100, None, None),
        ("2026-09", 0, None, None),
        ("2026-09", 9223372036854775808, None, None),
        ("2026-09", 100, "self", None),
    ],
)
def test_budget_rejects_invalid_scope_period_and_amount(tmp_path, month, amount, person, category):
    with FinanceRepository(tmp_path / "db" / "finance.sqlite3") as repository:
        with pytest.raises((TypeError, ValueError)):
            repository.add_budget(
                month=month,
                person=person,
                category=category,
                amount_minor_units=amount,
                confirm=True,
            )


def test_budget_api_confirms_independent_scopes_and_versioned_edits(tmp_path):
    with TestClient(create_app(data_root=tmp_path / "data")) as client:
        scopes = [
            {},
            {"person": "self"},
            {"macro": "Casa", "micro": "Mercado"},
            {"person": "self", "macro": "Casa", "micro": "Mercado"},
        ]
        saved = []
        for index, scope in enumerate(scopes):
            response = client.post(
                "/budgets",
                json={
                    "month": "2026-09",
                    "amount_minor_units": 10000 + index,
                    "confirmed": True,
                    **scope,
                },
            )
            assert response.status_code == 201
            saved.append(response.json()["budget"])
        assert len(client.get("/budgets", params={"month": "2026-09"}).json()["budgets"]) == 4
        assert (
            client.post(
                "/budgets",
                json={"month": "2026-09", "amount_minor_units": 5000, "confirmed": True},
            ).status_code
            == 409
        )
        first = saved[0]
        update = {
            "month": first["month"],
            "amount_minor_units": 9000,
            "confirmed": True,
            "active": False,
            "expected_updated_at": first["updated_at"],
        }
        response = client.put(f"/budgets/{first['budget_id']}", json=update)
        assert response.status_code == 200 and response.json()["budget"]["active"] is False
        assert client.put(f"/budgets/{first['budget_id']}", json=update).status_code == 409
        assert client.get("/budgets", params={"month": "2026-10"}).json()["budgets"] == []


def test_budget_screen_creates_category_scope_and_shows_both_realized_views(tmp_path, monkeypatch):
    import httpx2

    content = (
        b"Data,Valor,Identificador,Descri\xc3\xa7\xc3\xa3o\n"
        b"03/09/2026,-12.34,budget-row,Compra teste\n"
    )
    database = tmp_path / "data" / "db" / "finance.sqlite3"
    repository = FinanceRepository(database)
    repository.confirm_import(
        preview_nubank_csv(content, person=Person.SELF, source_key="budget-account"),
        source_key="budget-account",
        content=content,
    )
    repository.review_movement_type(
        "budget-account",
        "budget-row",
        MovementType.EXPENSE,
        confirm=True,
        category=Category("Casa", "Mercado"),
    )
    with TestClient(create_app(repository=repository)) as client:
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
        monkeypatch.setattr(
            httpx2,
            "put",
            lambda url, **kwargs: client.put(
                url.removeprefix("http://127.0.0.1:8000"), json=kwargs.get("json")
            ),
        )
        app = AppTest.from_file(
            Path(__file__).resolve().parents[1] / "app.py", default_timeout=15
        ).run()
        app.radio(key="data_mode_label").set_value("Meus dados locais").run()
        app.switch_page("pages/4_Orçamentos.py").run()
        app.date_input(key="budget-month").set_value(date(2026, 9, 1)).run()
        assert not app.exception
        assert any("Nenhum orçamento" in item.value for item in app.info)
        app.selectbox(key="budget-new-scope").select("Categoria").run()
        app.selectbox(key="budget-new-macro").select("Casa").run()
        app.selectbox(key="budget-new-micro").select("Mercado").run()
        app.text_input(key="budget-amount-new").set_value("100,00").run()
        app.checkbox(key="budget-confirm-new").check().run()
        app.button(key="budget-create").click().run()
        assert not app.exception
        budgets = client.get("/budgets", params={"month": "2026-09"}).json()["budgets"]
        assert len(budgets) == 1
        assert (budgets[0]["macro"], budgets[0]["micro"], budgets[0]["amount_minor_units"]) == (
            "Casa",
            "Mercado",
            10000,
        )


def test_budget_page_shows_purchase_and_cash_actuals(tmp_path, monkeypatch):
    import httpx2

    content = (
        b"Data,Valor,Identificador,Descri\xc3\xa7\xc3\xa3o\n"
        b"03/09/2026,-12.34,budget-row,Compra teste\n"
    )
    repository = FinanceRepository(tmp_path / "data" / "db" / "finance.sqlite3")
    repository.confirm_import(
        preview_nubank_csv(content, person=Person.SELF, source_key="budget-account"),
        source_key="budget-account",
        content=content,
    )
    repository.review_movement_type(
        "budget-account",
        "budget-row",
        MovementType.EXPENSE,
        confirm=True,
        category=Category("Casa", "Mercado"),
    )
    with TestClient(create_app(repository=repository)) as client:
        assert (
            client.post(
                "/budgets",
                json={
                    "month": "2026-09",
                    "macro": "Casa",
                    "micro": "Mercado",
                    "amount_minor_units": 10000,
                    "confirmed": True,
                },
            ).status_code
            == 201
        )
        monkeypatch.setattr(
            httpx2,
            "get",
            lambda url, **kwargs: client.get(
                url.removeprefix("http://127.0.0.1:8000"), params=kwargs.get("params")
            ),
        )
        app = AppTest.from_file(
            Path(__file__).resolve().parents[1] / "app.py", default_timeout=15
        ).run()
        app.radio(key="data_mode_label").set_value("Meus dados locais").run()
        app.switch_page("pages/4_Orçamentos.py").run()
        app.date_input(key="budget-month").set_value(date(2026, 9, 1)).run()
        assert not app.exception
        assert len(app.dataframe) == 1
        assert app.dataframe[0].value.iloc[0]["Realizado — compra"] == "R$ 12,34"
        assert app.dataframe[0].value.iloc[0]["Realizado — caixa"] == "R$ 12,34"


def test_budget_api_accepts_four_independent_scopes_and_audited_inactivation(tmp_path):
    with TestClient(create_app(data_root=tmp_path / "data")) as client:
        scopes = [
            {},
            {"person": "self"},
            {"macro": "Casa", "micro": "Mercado"},
            {"person": "self", "macro": "Casa", "micro": "Mercado"},
        ]
        created = []
        for index, scope in enumerate(scopes):
            result = client.post(
                "/budgets",
                json={
                    "month": "2026-09",
                    "amount_minor_units": 10000 + index,
                    **scope,
                    "confirmed": True,
                },
            )
            assert result.status_code == 201
            created.append(result.json()["budget"])
        assert len(client.get("/budgets", params={"month": "2026-09"}).json()["budgets"]) == 4
        assert len(client.get("/budgets", params={"month": "2026-10"}).json()["budgets"]) == 0
        assert (
            client.post(
                "/budgets", json={"month": "2026-09", "amount_minor_units": 5000, "confirmed": True}
            ).status_code
            == 409
        )
        budget = created[0]
        updated = client.put(
            f"/budgets/{budget['budget_id']}",
            json={
                "month": budget["month"],
                "amount_minor_units": budget["amount_minor_units"],
                "confirmed": True,
                "active": False,
                "expected_updated_at": budget["updated_at"],
            },
        )
        assert updated.status_code == 200 and updated.json()["budget"]["active"] is False
        assert (
            client.post(
                "/budgets", json={"month": "2026-09", "amount_minor_units": 5000, "confirmed": True}
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/budgets",
                json={"month": "2026-09", "amount_minor_units": 120.5, "confirmed": True},
            ).status_code
            == 422
        )


def tx(
    identifier: str,
    amount: int,
    kind: MovementType,
    occurred_on: date,
    *,
    category: Category | None = None,
    person: Person = Person.SELF,
    source: SourceKind = SourceKind.BANK_ACCOUNT,
    invoice_month: str | None = None,
    invoice_id: int | None = None,
    linked_invoice_id: int | None = None,
    purchase_kind: str | None = None,
) -> StoredTransaction:
    return StoredTransaction(
        transaction_id=identifier,
        source_key="synthetic",
        description=identifier,
        amount_minor_units=amount,
        currency="BRL",
        movement_type=kind,
        person=person,
        occurred_on=occurred_on,
        posted_on=None,
        category=category,
        source_kind=source,
        invoice_month=invoice_month,
        invoice_id=invoice_id,
        linked_invoice_id=linked_invoice_id,
        purchase_kind=purchase_kind,
    )
