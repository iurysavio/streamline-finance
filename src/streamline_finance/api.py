"""Local FastAPI boundary. Business rules stay in domain/importer/repository modules."""

from __future__ import annotations

from calendar import monthrange
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from streamline_finance.categorization import (
    CategorizationRule,
    suggest_category,
)
from streamline_finance.domain import Category, MovementType, Person, SourceKind
from streamline_finance.importers.c6_invoice import preview_c6_invoice
from streamline_finance.importers.nubank import ImportPreview, preview_nubank_csv
from streamline_finance.importers.nubank_invoice import preview_nubank_invoice
from streamline_finance.rules import HistoricalRuleError, load_expense_rules
from streamline_finance.storage import (
    FinanceRepository,
    ImportConflictError,
    ImportRejectedError,
    MatchDecision,
)
from streamline_finance.ui_summary import (
    build_spending_summary,
    build_spending_trend,
    cash_flow_transactions,
    compare_spending_periods,
    format_brl,
    in_reporting_range,
    purchase_view_transactions,
    top_expenses,
)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class ApiMessage(BaseModel):
    detail: str


class PreviewErrorResponse(BaseModel):
    code: str
    message: str
    line_number: int | None


class PreviewTransactionResponse(BaseModel):
    transaction_id: str
    description: str
    amount_minor_units: int
    currency: str
    movement_type: str
    person: str
    source_kind: str
    occurred_on: str
    source_fields: dict[str, str]


class PreviewResponse(BaseModel):
    can_confirm: bool
    transaction_count: int
    transactions: list[PreviewTransactionResponse]
    errors: list[PreviewErrorResponse]
    skipped_blank_lines: list[int]


class ImportConfirmationResponse(BaseModel):
    batch_id: int
    imported_count: int
    duplicate_count: int
    already_imported: bool


class TransactionResponse(BaseModel):
    transaction_id: str
    source_key: str
    description: str
    amount_minor_units: int
    currency: str
    movement_type: str
    person: str
    source_kind: str
    occurred_on: str
    invoice_month: str | None = None
    invoice_id: int | None = None
    linked_invoice_id: int | None = None
    purchase_kind: str | None = None
    purchase_kind_suggestion: str | None = None
    posted_on: str | None
    category: dict[str, str] | None


class TransactionsResponse(BaseModel):
    transactions: list[TransactionResponse]


class MovementReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    movement_type: MovementType
    confirmed: bool
    macro: str | None = Field(default=None, min_length=1, max_length=120)
    micro: str | None = Field(default=None, min_length=1, max_length=120)
    rule_id: str | None = Field(default=None, min_length=1, max_length=100)


class ClassificationCorrectionRequest(MovementReviewRequest):
    expected_movement_type: MovementType
    expected_macro: str | None = Field(default=None, min_length=1, max_length=120)
    expected_micro: str | None = Field(default=None, min_length=1, max_length=120)


class CategoryReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    macro: str = Field(min_length=1, max_length=120)
    micro: str = Field(min_length=1, max_length=120)
    confirmed: bool
    rule_id: str | None = Field(default=None, min_length=1, max_length=100)


class CategorizationRuleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=300)
    macro: str = Field(min_length=1, max_length=120)
    micro: str = Field(min_length=1, max_length=120)
    priority: int = Field(default=0, ge=-1000, le=1000)


class CategorizationRuleCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1, max_length=300)
    macro: str = Field(min_length=1, max_length=120)
    micro: str = Field(min_length=1, max_length=120)
    priority: int = Field(default=10, ge=-1000, le=1000)
    confirmed: bool


class CategorizationRuleUpdateRequest(CategorizationRuleCreateRequest):
    expected_updated_at: str
    active: bool


class CategorySuggestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rules: list[CategorizationRuleRequest] = Field(default_factory=list, max_length=500)


class CategorySuggestionResponse(BaseModel):
    status: str
    suggested_category: dict[str, str] | None
    matched_rule_ids: list[str]
    explanation: str


class HistoricalRuleResponse(BaseModel):
    rule_id: str
    description: str
    macro: str
    micro: str


class HistoricalRulesPreviewResponse(BaseModel):
    rules: list[HistoricalRuleResponse]
    rule_count: int
    skipped_without_description: int
    skipped_incomplete_categories: int
    excluded_descriptions: list[str]


class PaymentDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: MatchDecision
    confirmed: bool


class PaymentCandidateResponse(BaseModel):
    candidate_id: int
    expense_transaction_id: str
    payment_transaction_id: str
    amount_minor_units: int
    day_difference: int
    status: str


class PaymentCandidatesResponse(BaseModel):
    candidates: list[PaymentCandidateResponse]


class PersonTotalResponse(BaseModel):
    person: str
    amount_minor_units: int
    formatted_brl: str


class CategoryTotalResponse(BaseModel):
    macro: str
    micro: str
    amount_minor_units: int
    formatted_brl: str


class MonthlySummaryResponse(BaseModel):
    month: str
    person_filter: str | None
    total_minor_units: int
    formatted_brl: str
    transaction_count: int
    by_person: list[PersonTotalResponse]
    by_category: list[CategoryTotalResponse]


class SpendingTrendPointResponse(BaseModel):
    period: str
    group: str
    amount_minor_units: int
    formatted_brl: str


class SpendingTrendResponse(BaseModel):
    start: str
    end: str
    granularity: str
    dimension: str
    points: list[SpendingTrendPointResponse]


class TopExpenseResponse(BaseModel):
    transaction_id: str
    occurred_on: str
    invoice_month: str | None = None
    purchase_on: str | None = None
    description: str
    person: str
    category_macro: str
    category_micro: str
    amount_minor_units: int
    formatted_brl: str


class TopExpensesResponse(BaseModel):
    start: str
    end: str
    limit: int
    expenses: list[TopExpenseResponse]


class PeriodComparisonResponse(BaseModel):
    current_start: str
    current_end: str
    previous_start: str
    previous_end: str
    current_total_minor_units: int
    current_total_brl: str
    previous_total_minor_units: int
    previous_total_brl: str
    variation_minor_units: int
    variation_brl: str
    variation_percent: float | None


class UncategorizedResponse(BaseModel):
    count: int
    transaction_ids: list[str]


class UncategorizedCountResponse(BaseModel):
    count: int


class ImportRecordResponse(BaseModel):
    batch_id: int
    source_key: str
    imported_at: str
    row_count: int
    person: str
    source_kind: str


class ImportsResponse(BaseModel):
    imports: list[ImportRecordResponse]


class PurchaseKindRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str = Field(pattern="^(single|installment)$")
    confirmed: bool


class InvoicePaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_key: str = Field(min_length=1, max_length=100)
    transaction_id: str = Field(min_length=1, max_length=200)
    confirmed: bool


class BudgetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    person: Person | None = None
    macro: str | None = Field(default=None, min_length=1, max_length=120)
    micro: str | None = Field(default=None, min_length=1, max_length=120)
    amount_minor_units: StrictInt = Field(gt=0, le=9223372036854775807)
    confirmed: bool


class BudgetUpdateRequest(BudgetRequest):
    expected_updated_at: str
    active: bool


def create_app(
    *,
    repository: FinanceRepository | None = None,
    data_root: str | Path = "data",
) -> FastAPI:
    """Create API; default repository is opened only during app lifespan, never at import."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        owns_repository = repository is None
        app.state.repository = repository or FinanceRepository(
            Path(data_root) / "db" / "finance.sqlite3"
        )
        try:
            yield
        finally:
            if owns_repository:
                app.state.repository.close()

    app = FastAPI(
        title="Streamline Finance Local API",
        version="0.1.0",
        description="API local para revisar e importar dados financeiros privados.",
        lifespan=lifespan,
    )
    if repository is not None:
        app.state.repository = repository

    @app.middleware("http")
    async def allow_loopback_clients_only(request: Request, call_next):
        client_host = request.client.host if request.client is not None else None
        if client_host not in {"127.0.0.1", "::1", "testclient"}:
            return JSONResponse(
                status_code=403, content={"detail": "API aceita somente clientes locais"}
            )
        return await call_next(request)

    @app.exception_handler(ImportConflictError)
    async def conflict_handler(_: Request, exc: ImportConflictError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(ImportRejectedError)
    async def rejected_handler(_: Request, exc: ImportRejectedError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    def get_repository(request: Request) -> FinanceRepository:
        return request.app.state.repository

    def report_rows(request: Request, view: str):
        rows = get_repository(request).list_transactions()
        if view == "purchase":
            return purchase_view_transactions(rows)
        if view == "cash":
            return cash_flow_transactions(rows)
        return rows

    def report_dates(rows, view: str, start: date, end: date) -> tuple[date, date]:
        if view == "purchase" and any(row.invoice_month for row in rows):
            return start.replace(day=1), date(
                end.year, end.month, monthrange(end.year, end.month)[1]
            )
        return start, end

    async def read_upload(file: UploadFile) -> bytes:
        content = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Arquivo excede o limite local de 10 MiB")
        return content

    def parse_preview(
        content: bytes,
        source_key: str,
        person: Person,
        source_kind: SourceKind,
        import_format: str,
        invoice_month: str | None,
    ) -> ImportPreview:
        if import_format in {"c6_invoice", "nubank_invoice"}:
            if source_kind is not SourceKind.CREDIT_CARD:
                raise HTTPException(
                    status_code=422, detail="Fatura exige origem de cartão de crédito"
                )
            try:
                if invoice_month is None or len(invoice_month) != 7 or invoice_month[4] != "-":
                    raise ValueError
                date.fromisoformat(invoice_month + "-01")
            except ValueError as exc:
                raise HTTPException(
                    status_code=422, detail="Informe a competência da fatura como AAAA-MM"
                ) from exc
            parser = preview_c6_invoice if import_format == "c6_invoice" else preview_nubank_invoice
            return replace(
                parser(content, person=person, source_key=source_key),
                invoice_format=import_format,
                invoice_month=invoice_month,
            )
        if import_format != "nubank_statement" or invoice_month is not None:
            raise HTTPException(status_code=422, detail="Formato ou competência inválidos")
        return preview_nubank_csv(
            content,
            source_key=source_key,
            person=person,
            source_kind=source_kind,
        )

    @app.get("/health", response_model=ApiMessage)
    def health() -> ApiMessage:
        return ApiMessage(detail="local api ready")

    @app.get("/", response_model=ApiMessage)
    def root() -> ApiMessage:
        return ApiMessage(detail="Streamline Finance API local. Abra /docs para explorar as rotas.")

    @app.get("/openapi.json", include_in_schema=False)
    def openapi_documentation(request: Request):
        """Expose schema to local docs without advertising the broader OpenAPI endpoint."""
        return request.app.openapi()

    @app.middleware("http")
    async def protect_sensitive_responses(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith(
            (
                "/imports",
                "/transactions",
                "/payment-candidates",
                "/categories",
                "/invoices",
                "/budgets",
                "/categorization-rules",
            )
        ):
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.middleware("http")
    async def reject_cross_site_mutations(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            if origin is not None:
                from urllib.parse import urlparse

                parsed_origin = urlparse(origin)
                request_host = request.headers.get("host", "")
                if parsed_origin.netloc != request_host:
                    return JSONResponse(
                        status_code=403,
                        content={
                            "detail": "Cross-origin writes are not accepted by this local API"
                        },
                    )
        return await call_next(request)

    @app.post("/imports/preview", response_model=PreviewResponse)
    async def preview_import(
        file: Annotated[UploadFile, File()],
        source_key: Annotated[str, Form(min_length=1, max_length=100)],
        person: Annotated[Person, Form()],
        source_kind: Annotated[SourceKind, Form()] = SourceKind.BANK_ACCOUNT,
        import_format: Annotated[str, Form()] = "nubank_statement",
        invoice_month: Annotated[str | None, Form()] = None,
    ) -> PreviewResponse:
        content = await read_upload(file)
        preview = parse_preview(
            content, source_key, person, source_kind, import_format, invoice_month
        )
        return _preview_response(preview)

    @app.post("/imports/confirm", response_model=ImportConfirmationResponse)
    async def confirm_import(
        request: Request,
        response: Response,
        file: Annotated[UploadFile, File()],
        source_key: Annotated[str, Form(min_length=1, max_length=100)],
        person: Annotated[Person, Form()],
        confirmed: Annotated[bool, Form()],
        source_kind: Annotated[SourceKind, Form()] = SourceKind.BANK_ACCOUNT,
        import_format: Annotated[str, Form()] = "nubank_statement",
        invoice_month: Annotated[str | None, Form()] = None,
    ) -> ImportConfirmationResponse:
        if not confirmed:
            raise HTTPException(
                status_code=409,
                detail="Importação não gravada. Confira a prévia e confirme explicitamente.",
            )
        content = await read_upload(file)
        preview = parse_preview(
            content, source_key, person, source_kind, import_format, invoice_month
        )
        if not preview.can_confirm:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": "Importação recusada; corrija os erros da prévia.",
                    "errors": [
                        error.model_dump(mode="json") for error in _preview_response(preview).errors
                    ],
                },
            )
        try:
            result = get_repository(request).confirm_import(
                preview,
                source_key=source_key,
                content=content,
            )
        except (ValueError, ImportRejectedError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        response.status_code = 200 if result.already_imported else 201
        return ImportConfirmationResponse(
            batch_id=result.batch_id,
            imported_count=result.imported_count,
            duplicate_count=result.duplicate_count,
            already_imported=result.already_imported,
        )

    @app.get("/imports", response_model=ImportsResponse)
    def list_imports(request: Request) -> ImportsResponse:
        imports = get_repository(request).list_imports()
        return ImportsResponse(
            imports=[
                ImportRecordResponse(
                    batch_id=row.batch_id,
                    source_key=row.source_key,
                    imported_at=row.imported_at,
                    row_count=row.row_count,
                    person=row.person.value,
                    source_kind=row.source_kind.value,
                )
                for row in imports
            ]
        )

    @app.get("/invoices")
    def list_invoices(request: Request):
        return {
            "invoices": [
                {
                    "batch_id": row.batch_id,
                    "source_key": row.source_key,
                    "invoice_month": row.invoice_month,
                    "person": row.person.value,
                    "total_minor_units": row.total_minor_units,
                    "expense_minor_units": row.expense_minor_units,
                    "pending_count": row.pending_count,
                    "paid_minor_units": row.paid_minor_units,
                    "remaining_minor_units": (
                        row.expense_minor_units - row.paid_minor_units
                        if row.pending_count == 0
                        else None
                    ),
                }
                for row in get_repository(request).list_invoices()
            ]
        }

    @app.post("/invoices/{invoice_id}/payments")
    def link_invoice_payment(request: Request, invoice_id: int, body: InvoicePaymentRequest):
        try:
            get_repository(request).link_invoice_payment(
                invoice_id, body.source_key, body.transaction_id, confirm=body.confirmed
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"detail": "Pagamento vinculado à fatura"}

    @app.delete("/invoices/{invoice_id}/payments/{source_key}/{transaction_id}")
    def unlink_invoice_payment(
        request: Request,
        invoice_id: int,
        source_key: str,
        transaction_id: str,
        confirmed: bool = False,
    ):
        try:
            get_repository(request).unlink_invoice_payment(
                invoice_id, source_key, transaction_id, confirm=confirmed
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"detail": "Vínculo removido"}

    @app.get("/budgets")
    def list_budgets(request: Request, month: str | None = None):
        if month is not None:
            try:
                if len(month) != 7 or month[4] != "-":
                    raise ValueError
                date.fromisoformat(f"{month}-01")
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="Mês deve usar AAAA-MM válido") from exc
        return {
            "budgets": [
                _budget_response(row) for row in get_repository(request).list_budgets(month=month)
            ]
        }

    @app.post("/budgets", status_code=201)
    def create_budget(request: Request, body: BudgetRequest):
        if not body.confirmed:
            raise HTTPException(status_code=409, detail="Confirme a criação do orçamento")
        if (body.macro is None) != (body.micro is None):
            raise HTTPException(status_code=422, detail="Informe macro e microcategoria juntas")
        try:
            budget = get_repository(request).add_budget(
                month=body.month,
                person=body.person,
                category=(Category(body.macro, body.micro) if body.macro is not None else None),
                amount_minor_units=body.amount_minor_units,
                confirm=True,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"budget": _budget_response(budget)}

    @app.put("/budgets/{budget_id}")
    def update_budget(request: Request, budget_id: int, body: BudgetUpdateRequest):
        if not body.confirmed:
            raise HTTPException(status_code=409, detail="Confirme a alteração do orçamento")
        if (body.macro is None) != (body.micro is None):
            raise HTTPException(status_code=422, detail="Informe macro e microcategoria juntas")
        try:
            budget = get_repository(request).update_budget(
                budget_id,
                month=body.month,
                person=body.person,
                category=(Category(body.macro, body.micro) if body.macro is not None else None),
                amount_minor_units=body.amount_minor_units,
                active=body.active,
                expected_updated_at=body.expected_updated_at,
                confirm=True,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Orçamento não encontrado") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"budget": _budget_response(budget)}

    @app.get("/transactions", response_model=TransactionsResponse)
    def list_transactions(
        request: Request,
        source_key: Annotated[str | None, Query(max_length=100)] = None,
        person: Person | None = None,
        movement_type: MovementType | None = None,
        uncategorized_only: bool = False,
    ) -> TransactionsResponse:
        transactions = get_repository(request).list_transactions()
        filtered = [
            transaction
            for transaction in transactions
            if (source_key is None or transaction.source_key == source_key)
            and (person is None or transaction.person is person)
            and (movement_type is None or transaction.movement_type is movement_type)
            and (
                not uncategorized_only
                or (
                    transaction.movement_type is MovementType.EXPENSE
                    and transaction.category is None
                )
            )
        ]
        return TransactionsResponse(transactions=[_transaction_response(row) for row in filtered])

    @app.post(
        "/transactions/{source_key}/{transaction_id}/purchase-kind",
        response_model=TransactionResponse,
    )
    def confirm_purchase_kind(
        request: Request,
        source_key: str,
        transaction_id: str,
        body: PurchaseKindRequest,
    ) -> TransactionResponse:
        try:
            row = get_repository(request).confirm_purchase_kind(
                source_key, transaction_id, body.kind, confirm=body.confirmed
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return _transaction_response(row)

    @app.get("/transactions/{source_key}/{transaction_id}", response_model=TransactionResponse)
    def get_transaction(
        request: Request,
        source_key: str,
        transaction_id: str,
    ) -> TransactionResponse:
        try:
            transaction = get_repository(request).get_transaction(
                transaction_id, source_key=source_key
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Transação não encontrada") from exc
        return _transaction_response(transaction)

    @app.post(
        "/transactions/{source_key}/{transaction_id}/movement-type",
        response_model=TransactionResponse,
    )
    def review_movement_type(
        request: Request,
        source_key: str,
        transaction_id: str,
        body: MovementReviewRequest,
    ) -> TransactionResponse:
        if not body.confirmed:
            raise HTTPException(status_code=409, detail="Confirmação explícita é necessária")
        if (body.macro is None) != (body.micro is None):
            raise HTTPException(status_code=422, detail="Forneça macro e micro categoria juntos")
        try:
            row = get_repository(request).review_movement_type(
                source_key,
                transaction_id,
                body.movement_type,
                confirm=True,
                category=(
                    Category(body.macro.strip(), body.micro.strip())
                    if body.macro is not None and body.micro is not None
                    else None
                ),
                rule_id=body.rule_id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Transação não encontrada") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return _transaction_response(row)

    @app.post(
        "/transactions/{source_key}/{transaction_id}/correction",
        response_model=TransactionResponse,
    )
    def correct_classification(
        request: Request,
        source_key: str,
        transaction_id: str,
        body: ClassificationCorrectionRequest,
    ) -> TransactionResponse:
        if not body.confirmed:
            raise HTTPException(status_code=409, detail="Confirmação explícita é necessária")
        if (body.macro is None) != (body.micro is None) or (
            (body.expected_macro is None) != (body.expected_micro is None)
        ):
            raise HTTPException(status_code=422, detail="Forneça macro e micro categoria juntos")
        if body.movement_type is MovementType.EXPENSE and body.macro is None:
            raise HTTPException(status_code=422, detail="Selecione macro e micro para a despesa")
        if body.movement_type is not MovementType.EXPENSE and body.macro is not None:
            raise HTTPException(status_code=422, detail="Somente despesas podem ter categoria")
        try:
            row = get_repository(request).correct_classification(
                source_key,
                transaction_id,
                body.movement_type,
                expected_movement_type=body.expected_movement_type,
                expected_category=(
                    Category(body.expected_macro, body.expected_micro)
                    if body.expected_macro is not None and body.expected_micro is not None
                    else None
                ),
                category=(
                    Category(body.macro, body.micro)
                    if body.macro is not None and body.micro is not None
                    else None
                ),
                confirm=True,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Transação não encontrada") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return _transaction_response(row)

    @app.get("/transactions/{source_key}/{transaction_id}/reviews")
    def transaction_reviews(request: Request, source_key: str, transaction_id: str):
        repository = get_repository(request)
        try:
            repository.get_transaction(transaction_id, source_key=source_key)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Transação não encontrada") from exc
        return {
            "reviews": [
                {"previous_value": before, "new_value": after, "reviewed_at": timestamp}
                for before, after, timestamp in repository.list_reviews(source_key, transaction_id)
            ]
        }

    @app.post(
        "/transactions/{source_key}/{transaction_id}/category-suggestion",
        response_model=CategorySuggestionResponse,
    )
    def suggest_transaction_category(
        request: Request,
        source_key: str,
        transaction_id: str,
        body: CategorySuggestionRequest,
    ) -> CategorySuggestionResponse:
        repository = get_repository(request)
        try:
            stored = repository.get_transaction(transaction_id, source_key=source_key)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Transação não encontrada") from exc
        transaction = _domain_transaction(stored)
        rules = _categorization_rules(body.rules)
        result = suggest_category(transaction, rules)
        return CategorySuggestionResponse(
            status=result.status.value,
            suggested_category=_category_response(result.suggested_category),
            matched_rule_ids=list(result.matched_rule_ids),
            explanation=result.explanation,
        )

    @app.get("/categories")
    def list_categories(request: Request):
        return {
            "categories": [
                _category_response(category)
                for category in get_repository(request).list_categories()
            ]
        }

    @app.get("/categorization-rules")
    def list_categorization_rules(request: Request):
        return {
            "rules": [
                _categorization_rule_response(row)
                for row in get_repository(request).list_categorization_rules()
            ]
        }

    @app.post("/categorization-rules", status_code=201)
    def create_categorization_rule(request: Request, body: CategorizationRuleCreateRequest):
        if not body.confirmed:
            raise HTTPException(status_code=409, detail="Confirme o cadastro da regra")
        try:
            row = get_repository(request).add_categorization_rule(
                CategorizationRule(
                    f"manual-{uuid4().hex}",
                    body.description,
                    Category(body.macro, body.micro),
                    body.priority,
                )
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"rule": _categorization_rule_response(row)}

    @app.put("/categorization-rules/{rule_id}")
    def update_categorization_rule(
        request: Request, rule_id: str, body: CategorizationRuleUpdateRequest
    ):
        if not body.confirmed:
            raise HTTPException(status_code=409, detail="Confirme a alteração da regra")
        try:
            row = get_repository(request).update_categorization_rule(
                CategorizationRule(
                    rule_id, body.description, Category(body.macro, body.micro), body.priority
                ),
                active=body.active,
                expected_updated_at=body.expected_updated_at,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Regra não encontrada") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"rule": _categorization_rule_response(row)}

    @app.get("/categorization-rules/{rule_id}/history")
    def categorization_rule_history(request: Request, rule_id: str):
        repository = get_repository(request)
        if not any(rule.rule_id == rule_id for rule in repository.list_categorization_rules()):
            raise HTTPException(status_code=404, detail="Regra não encontrada")
        return {"history": repository.list_categorization_rule_history(rule_id)}

    @app.get("/categories/registered")
    def list_registered_categories(request: Request):
        return {
            "categories": [
                {**_category_response(category), "usage_count": count}
                for category, count in get_repository(request).list_registered_categories()
            ]
        }

    @app.post("/categories")
    def add_category(request: Request, body: CategoryReviewRequest):
        if not body.confirmed:
            raise HTTPException(status_code=409, detail="Confirmação explícita é necessária")
        try:
            get_repository(request).add_category(Category(body.macro, body.micro))
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"detail": "Categoria cadastrada"}

    @app.delete("/categories")
    def delete_category(
        request: Request,
        macro: Annotated[str, Query(min_length=1, max_length=120)],
        micro: Annotated[str, Query(min_length=1, max_length=120)],
        confirmed: bool = False,
    ):
        if not confirmed:
            raise HTTPException(status_code=409, detail="Confirme a exclusão da categoria")
        try:
            get_repository(request).delete_category(Category(macro, micro))
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail="Categoria cadastrada não encontrada"
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"detail": "Categoria removida"}

    @app.post(
        "/categories/historical-rules/preview",
        response_model=HistoricalRulesPreviewResponse,
    )
    async def preview_historical_rules(
        file: Annotated[UploadFile, File()],
        confirm_column_mapping: Annotated[bool, Form()],
    ) -> HistoricalRulesPreviewResponse:
        content = await read_upload(file)
        try:
            loaded = load_expense_rules(
                content,
                confirm_column_mapping=confirm_column_mapping,
            )
        except HistoricalRuleError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": exc.code, "message": exc.message},
            ) from exc
        return HistoricalRulesPreviewResponse(
            rules=[
                HistoricalRuleResponse(
                    rule_id=rule.rule_id,
                    description=rule.description,
                    macro=rule.category.macro,
                    micro=rule.category.micro,
                )
                for rule in loaded.rules
            ],
            rule_count=loaded.rule_count,
            skipped_without_description=loaded.skipped_without_description,
            skipped_incomplete_categories=loaded.skipped_incomplete_categories,
            excluded_descriptions=list(loaded.excluded_descriptions),
        )

    @app.post(
        "/transactions/{source_key}/{transaction_id}/category",
        response_model=TransactionResponse,
    )
    def confirm_transaction_category(
        request: Request,
        source_key: str,
        transaction_id: str,
        body: CategoryReviewRequest,
    ) -> TransactionResponse:
        if not body.confirmed:
            raise HTTPException(status_code=409, detail="Confirmação explícita é necessária")
        try:
            row = get_repository(request).confirm_category(
                source_key,
                transaction_id,
                Category(body.macro.strip(), body.micro.strip()),
                confirm=True,
                rule_id=body.rule_id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Transação não encontrada") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return _transaction_response(row)

    @app.post(
        "/transactions/{source_key}/{transaction_id}/category-suggestion/confirm",
        response_model=TransactionResponse,
    )
    def confirm_transaction_suggestion(
        request: Request,
        source_key: str,
        transaction_id: str,
        body: CategoryReviewRequest,
    ) -> TransactionResponse:
        return confirm_transaction_category(request, source_key, transaction_id, body)

    @app.get("/reports/monthly-spending", response_model=MonthlySummaryResponse)
    def monthly_spending(
        request: Request,
        month: Annotated[str, Query(pattern=r"^\d{4}-\d{2}$")],
        person: Person | None = None,
        view: Literal["invoice", "purchase", "cash"] = "invoice",
    ) -> MonthlySummaryResponse:
        year, month_number = (int(part) for part in month.split("-"))
        if not 1 <= month_number <= 12:
            raise HTTPException(status_code=422, detail="Mês deve estar entre 01 e 12")
        # Validate calendar month and preserve project date meaning (date-only, no timezone shift).
        date(year, month_number, monthrange(year, month_number)[1])
        summary = build_spending_summary(
            report_rows(request, view),
            month=month,
            person=person.value if person is not None else None,
        )
        return MonthlySummaryResponse(
            month=summary.month,
            person_filter=person.value if person is not None else None,
            total_minor_units=summary.total_minor_units,
            formatted_brl=format_brl(summary.total_minor_units),
            transaction_count=summary.transaction_count,
            by_person=[
                PersonTotalResponse(
                    person=name,
                    amount_minor_units=value,
                    formatted_brl=format_brl(value),
                )
                for name, value in sorted(summary.by_person.items())
            ],
            by_category=[
                CategoryTotalResponse(
                    macro=macro,
                    micro=micro,
                    amount_minor_units=value,
                    formatted_brl=format_brl(value),
                )
                for (macro, micro), value in sorted(summary.by_category.items())
            ],
        )

    @app.get("/reports/spending-trend", response_model=SpendingTrendResponse)
    def spending_trend(
        request: Request,
        start: Annotated[date, Query()],
        end: Annotated[date, Query()],
        granularity: Annotated[str, Query(pattern="^(day|week|month)$")],
        dimension: Annotated[str, Query(pattern="^(total|person|macro|micro)$")],
        person: Person | None = None,
        view: Literal["invoice", "purchase", "cash"] = "invoice",
    ) -> SpendingTrendResponse:
        if start > end:
            raise HTTPException(status_code=422, detail="Data inicial deve ser anterior à final")
        transactions = report_rows(request, view)
        if person is not None:
            transactions = tuple(row for row in transactions if row.person is person)
        start, end = report_dates(transactions, view, start, end)
        points = build_spending_trend(
            transactions,
            start=start,
            end=end,
            granularity=granularity,
            dimension=dimension,
        )
        return SpendingTrendResponse(
            start=start.isoformat(),
            end=end.isoformat(),
            granularity=granularity,
            dimension=dimension,
            points=[
                SpendingTrendPointResponse(
                    period=point.period,
                    group=point.group,
                    amount_minor_units=point.amount_minor_units,
                    formatted_brl=format_brl(point.amount_minor_units),
                )
                for point in points
            ],
        )

    @app.get("/reports/top-expenses", response_model=TopExpensesResponse)
    def report_top_expenses(
        request: Request,
        start: Annotated[date, Query()],
        end: Annotated[date, Query()],
        person: Person | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 10,
        view: Literal["invoice", "purchase", "cash"] = "invoice",
    ) -> TopExpensesResponse:
        if start > end:
            raise HTTPException(status_code=422, detail="Data inicial deve ser anterior à final")
        transactions = report_rows(request, view)
        start, end = report_dates(transactions, view, start, end)
        expenses = top_expenses(
            transactions,
            start=start,
            end=end,
            person=person.value if person else None,
            limit=limit,
        )
        return TopExpensesResponse(
            start=start.isoformat(),
            end=end.isoformat(),
            limit=limit,
            expenses=[
                TopExpenseResponse(
                    transaction_id=row.transaction_id,
                    occurred_on=row.occurred_on.isoformat(),
                    invoice_month=row.invoice_month,
                    purchase_on=row.purchase_on.isoformat() if row.purchase_on else None,
                    description=row.description,
                    person=row.person,
                    category_macro=row.category_macro,
                    category_micro=row.category_micro,
                    amount_minor_units=row.amount_minor_units,
                    formatted_brl=format_brl(row.amount_minor_units),
                )
                for row in expenses
            ],
        )

    @app.get("/reports/period-comparison", response_model=PeriodComparisonResponse)
    def report_period_comparison(
        request: Request,
        start: Annotated[date, Query()],
        end: Annotated[date, Query()],
        person: Person | None = None,
        view: Literal["invoice", "purchase", "cash"] = "invoice",
    ) -> PeriodComparisonResponse:
        if start > end:
            raise HTTPException(status_code=422, detail="Data inicial deve ser anterior à final")
        rows = report_rows(request, view)
        start, end = report_dates(rows, view, start, end)
        comparison = compare_spending_periods(
            rows,
            start=start,
            end=end,
            person=person.value if person else None,
            compare_by_month=view == "purchase" and any(row.invoice_month for row in rows),
        )
        return PeriodComparisonResponse(
            current_start=comparison.current_start.isoformat(),
            current_end=comparison.current_end.isoformat(),
            previous_start=comparison.previous_start.isoformat(),
            previous_end=comparison.previous_end.isoformat(),
            current_total_minor_units=comparison.current_total_minor_units,
            current_total_brl=format_brl(comparison.current_total_minor_units),
            previous_total_minor_units=comparison.previous_total_minor_units,
            previous_total_brl=format_brl(comparison.previous_total_minor_units),
            variation_minor_units=comparison.variation_minor_units,
            variation_brl=format_brl(comparison.variation_minor_units),
            variation_percent=comparison.variation_percent,
        )

    @app.get("/transactions/uncategorized", response_model=UncategorizedCountResponse)
    def list_uncategorized_expenses(
        request: Request,
        start: date | None = None,
        end: date | None = None,
        person: Person | None = None,
        view: Literal["invoice", "purchase", "cash"] = "invoice",
    ) -> UncategorizedCountResponse:
        if (start is None) != (end is None):
            raise HTTPException(status_code=422, detail="Informe data inicial e final juntas")
        if start is not None and end is not None and start > end:
            raise HTTPException(status_code=422, detail="Data inicial deve ser anterior à final")
        transactions = report_rows(request, view)
        if start is not None and end is not None:
            start, end = report_dates(transactions, view, start, end)
        uncategorized = [
            row
            for row in transactions
            if row.movement_type is MovementType.EXPENSE
            and row.category is None
            and (start is None or end is None or in_reporting_range(row, start, end))
            and (person is None or row.person is person)
        ]
        return UncategorizedCountResponse(count=len(uncategorized))

    @app.post("/payment-candidates/refresh", response_model=PaymentCandidatesResponse)
    def refresh_payment_candidates(
        request: Request,
        window_days: Annotated[int, Query(ge=0, le=60)] = 5,
    ) -> PaymentCandidatesResponse:
        candidates = get_repository(request).refresh_payment_candidates(window_days=window_days)
        return PaymentCandidatesResponse(
            candidates=[_candidate_response(candidate) for candidate in candidates]
        )

    @app.get("/payment-candidates", response_model=PaymentCandidatesResponse)
    def list_payment_candidates(request: Request) -> PaymentCandidatesResponse:
        candidates = get_repository(request).list_payment_candidates()
        return PaymentCandidatesResponse(
            candidates=[_candidate_response(candidate) for candidate in candidates]
        )

    @app.post(
        "/payment-candidates/{candidate_id}/decision", response_model=PaymentCandidateResponse
    )
    def decide_payment_candidate(
        request: Request,
        candidate_id: int,
        body: PaymentDecisionRequest,
    ) -> PaymentCandidateResponse:
        if not body.confirmed:
            raise HTTPException(status_code=409, detail="Confirmação explícita é necessária")
        try:
            candidate = get_repository(request).decide_payment_candidate(
                candidate_id, body.decision
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Candidato não encontrado") from exc
        return _candidate_response(candidate)

    return app


def _preview_response(preview: ImportPreview) -> PreviewResponse:
    return PreviewResponse(
        can_confirm=preview.can_confirm,
        transaction_count=len(preview.transactions),
        transactions=[
            PreviewTransactionResponse(
                transaction_id=row.transaction.transaction_id,
                description=row.transaction.description,
                amount_minor_units=row.transaction.amount.minor_units,
                currency=row.transaction.amount.currency,
                movement_type=row.transaction.movement_type.value,
                person=row.transaction.person.value,
                source_kind=row.transaction.source_kind.value,
                occurred_on=row.transaction.occurred_on.isoformat(),
                source_fields=dict(row.source_fields),
            )
            for row in preview.transactions
        ],
        errors=[
            PreviewErrorResponse(
                code=error.code.value,
                message=error.message,
                line_number=error.line_number,
            )
            for error in preview.errors
        ],
        skipped_blank_lines=list(preview.skipped_blank_lines),
    )


def _transaction_response(transaction) -> TransactionResponse:
    return TransactionResponse(
        transaction_id=transaction.transaction_id,
        source_key=transaction.source_key,
        description=transaction.description,
        amount_minor_units=transaction.amount_minor_units,
        currency=transaction.currency,
        movement_type=transaction.movement_type.value,
        person=transaction.person.value,
        source_kind=transaction.source_kind.value,
        occurred_on=transaction.occurred_on.isoformat(),
        invoice_month=transaction.invoice_month,
        invoice_id=transaction.invoice_id,
        linked_invoice_id=transaction.linked_invoice_id,
        purchase_kind=transaction.purchase_kind,
        purchase_kind_suggestion=transaction.purchase_kind_suggestion,
        posted_on=transaction.posted_on.isoformat() if transaction.posted_on else None,
        category=_category_response(transaction.category),
    )


def _category_response(category: Category | None) -> dict[str, str] | None:
    if category is None:
        return None
    return {"macro": category.macro, "micro": category.micro}


def _candidate_response(candidate) -> PaymentCandidateResponse:
    return PaymentCandidateResponse(
        candidate_id=candidate.candidate_id,
        expense_transaction_id=candidate.expense_transaction_id,
        payment_transaction_id=candidate.payment_transaction_id,
        amount_minor_units=candidate.amount_minor_units,
        day_difference=candidate.day_difference,
        status=candidate.status.value,
    )


def _domain_transaction(stored):
    from streamline_finance.domain import Money, Transaction

    return Transaction(
        transaction_id=stored.transaction_id,
        description=stored.description,
        amount=Money(stored.amount_minor_units, stored.currency),
        movement_type=stored.movement_type,
        person=stored.person,
        occurred_on=stored.occurred_on,
        posted_on=stored.posted_on,
        category=stored.category,
        source_key=stored.source_key,
        source_kind=stored.source_kind,
    )


def _categorization_rules(
    payload: list[CategorizationRuleRequest],
) -> list[CategorizationRule]:
    rules: list[CategorizationRule] = []
    for item in payload:
        rules.append(
            CategorizationRule(
                rule_id=item.rule_id,
                description=item.description,
                category=Category(macro=item.macro, micro=item.micro),
                priority=item.priority,
            )
        )
    return rules


def _categorization_rule_response(row):
    return {
        "rule_id": row.rule_id,
        "description": row.description,
        "macro": row.category.macro,
        "micro": row.category.micro,
        "priority": row.priority,
        "active": row.active,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _budget_response(row):
    return {
        "budget_id": row.budget_id,
        "month": row.month,
        "person": row.person.value if row.person else None,
        "macro": row.category.macro if row.category else None,
        "micro": row.category.micro if row.category else None,
        "amount_minor_units": row.amount_minor_units,
        "active": row.active,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


app = create_app()
