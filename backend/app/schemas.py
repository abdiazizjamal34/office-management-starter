from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Literal


class ServiceCategory(str, Enum):
    visa = "visa"
    ticketing = "ticketing"
    facilitation = "facilitation"


class PaymentType(str, Enum):
    deposit = "deposit"
    full = "full"
    partial = "partial"
    refund = "refund"


class PaymentMethod(str, Enum):
    cash = "cash"
    bank_transfer = "bank_transfer"
    card = "card"
    mobile_money = "mobile_money"
    other = "other"


class LoginInput(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class TokenOutput(BaseModel):
    access_token: str
    token_type: str = "bearer"


class DepartmentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=2000)


class DepartmentOutput(BaseModel):
    id: int
    name: str
    description: str
    is_active: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class EmployeeCreate(BaseModel):
    user_id: int | None = None
    department_id: int | None = None
    employee_number: str = Field(min_length=1, max_length=40)
    job_title: str = Field(default="", max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    hire_date: date | None = None


class EmployeeOutput(BaseModel):
    id: int
    user_id: int | None
    department_id: int | None
    employee_number: str
    job_title: str
    phone: str | None
    hire_date: date | None
    employment_status: str
    created_at: datetime


class FinancialEntryCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    category: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=2000)


class FinancialEntryOutput(BaseModel):
    id: int
    amount: Decimal
    currency: str
    category: str
    description: str
    created_at: datetime




class TelegramLinkCodeOutput(BaseModel):
    code: str
    expires_in_seconds: int = 600


class TelegramLinkVerifyInput(BaseModel):
    code: str = Field(min_length=32, max_length=32)
    telegram_id: int = Field(gt=0)
    telegram_username: str | None = Field(default=None, max_length=100)


class TelegramLinkVerifyOutput(BaseModel):
    status: str
    message: str


class TelegramStaffCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    email: str = Field(min_length=5, max_length=254)
    phone: str | None = Field(default=None, max_length=40)
    telegram_username: str | None = Field(default=None, max_length=100)
    employee_number: str = Field(min_length=1, max_length=40)
    job_title: str = Field(default="", max_length=120)
    department_id: int | None = None
    role_name: Literal[
        "staff",
        "department_manager",
        "hr_manager",
        "finance_manager",
        "accountant",
    ] = "staff"


class StaffInvitationClaim(BaseModel):
    token: str = Field(min_length=32, max_length=32)
    telegram_id: int = Field(gt=0)
    telegram_username: str | None = Field(default=None, max_length=100)


class StaffTelegramUsernameUpdate(BaseModel):
    telegram_username: str = Field(min_length=5, max_length=33)


class StaffOnboardingComplete(BaseModel):
    invite_token: str = Field(min_length=32, max_length=32)
    init_data: str = Field(min_length=1, max_length=4096)
    password: str = Field(min_length=12, max_length=200)




class ServiceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str = Field(default="", max_length=3000)
    category: ServiceCategory = ServiceCategory.facilitation
    base_price: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    # Ticketing-specific (required if category=ticketing)
    buy_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    sell_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    estimated_days: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_ticketing_prices(self) -> "ServiceCreate":
        if self.category == ServiceCategory.ticketing:
            if self.buy_price is None or self.sell_price is None:
                raise ValueError("Ticketing services require buy_price and sell_price")
            if self.sell_price < self.buy_price:
                raise ValueError("sell_price must be >= buy_price")
        return self


class ServiceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=3000)
    category: ServiceCategory | None = None
    base_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    buy_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    sell_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    estimated_days: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class ServiceRequirementCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)
    is_required: bool = True
    sort_order: int = Field(default=0, ge=0)


class ServiceRequirementOutput(BaseModel):
    id: int
    service_id: int
    title: str
    description: str
    is_required: bool
    sort_order: int
    created_at: datetime


class ServiceOutput(BaseModel):
    id: int
    name: str
    description: str
    category: ServiceCategory
    base_price: Decimal
    currency: str = "ETB"
    buy_price: Decimal | None = None
    sell_price: Decimal | None = None
    commission: Decimal | None = None  # computed: sell_price - buy_price
    estimated_days: int | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    requirements: list[ServiceRequirementOutput] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)

    @property
    def computed_commission(self) -> Decimal | None:
        if self.buy_price is not None and self.sell_price is not None:
            return self.sell_price - self.buy_price
        return None



class CustomerCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    phone: str = Field(min_length=5, max_length=40)
    email: str | None = Field(default=None, max_length=254)


class CustomerOutput(BaseModel):
    id: int
    full_name: str
    phone: str
    email: str | None
    created_at: datetime






class ServiceRequestCreate(BaseModel):
    customer_id: int
    service_id: int
    assigned_to: int | None = None
    notes: str = Field(default="", max_length=3000)
    # Quoted price at creation (overrides service base_price)
    quoted_price: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    # Ticketing-specific (required if service.category == ticketing)
    from_city: str | None = Field(default=None, max_length=100)
    to_city: str | None = Field(default=None, max_length=100)
    buy_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    sell_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)

    @model_validator(mode="after")
    def validate_ticketing_prices(self) -> "ServiceRequestCreate":
        # Note: We can't validate category here since it's not in this model.
        # Validation happens at the API endpoint after fetching the service.
        return self


class ServiceRequestTicketingUpdate(BaseModel):
    # Called when ticket is secured
    ticket_number: str = Field(min_length=1, max_length=50)
    buy_price: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    sell_price: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    invoice_ref: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def validate_prices(self) -> "ServiceRequestTicketingUpdate":
        if self.sell_price < self.buy_price:
            raise ValueError("sell_price must be >= buy_price")
        return self


class ServiceRequestOutput(BaseModel):
    id: int
    tracking_id: str  # customer phone
    customer_id: int
    customer_name_snapshot: str
    customer_phone_snapshot: str
    service_id: int
    service_name_snapshot: str
    service_category: ServiceCategory
    quoted_price: Decimal
    price_snapshot: Decimal  # legacy, equals quoted_price at creation
    currency: str
    status: str
    notes: str
    # Ticketing fields
    from_city: str | None = None
    to_city: str | None = None
    ticket_number: str | None = None
    invoice_ref: str | None = None
    buy_price: Decimal | None = None
    sell_price: Decimal | None = None
    commission: Decimal | None = None  # computed
    # Progress
    assigned_to: int | None = None
    assignee_name: str | None = None
    created_by: int
    creator_name: str
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    # Aggregated
    total_paid: Decimal = Decimal("0")
    balance_due: Decimal = Decimal("0")
    requirements: list[ServiceRequirementOutput] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)

    @property
    def computed_commission(self) -> Decimal | None:
        if self.buy_price is not None and self.sell_price is not None:
            return self.sell_price - self.buy_price
        return None


class ServiceRequestPaymentCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    payment_type: PaymentType
    payment_method: PaymentMethod = PaymentMethod.cash
    reference: str | None = Field(default=None, max_length=100)
    received_at: datetime | None = None  # defaults to now


class ServiceRequestPaymentOutput(BaseModel):
    id: int
    request_id: int
    amount: Decimal
    currency: str
    payment_type: PaymentType
    payment_method: PaymentMethod
    reference: str | None = None
    received_at: datetime
    recorded_by: int | None = None
    recorder_name: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ServiceRequestFinancialSummary(BaseModel):
    request_id: int
    quoted_price: Decimal
    total_paid: Decimal
    balance_due: Decimal
    service_category: ServiceCategory
    # Ticketing-specific
    buy_price: Decimal | None = None
    sell_price: Decimal | None = None
    commission: Decimal | None = None


class ServiceRequestStatusUpdate(BaseModel):
    status: Literal[
        "in_progress",
        "ready",
        "completed",
        "cancelled",
    ]
    note: str = Field(default="", max_length=2000)


# ============================================================
# TICKET REQUESTS (Standalone - no service dependency)
# ============================================================

class TicketRequestCreate(BaseModel):
    customer_id: int
    from_city: str = Field(min_length=2, max_length=100)
    to_city: str = Field(min_length=2, max_length=100)
    travel_date: datetime | None = None
    buy_price: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    sell_price: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    notes: str = Field(default="", max_length=3000)
    airline_pnr: str | None = Field(default=None, max_length=50)
    ticket_number: str | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def validate_prices(self) -> "TicketRequestCreate":
        if self.sell_price < self.buy_price:
            raise ValueError("sell_price must be >= buy_price")
        return self


class TicketRequestUpdate(BaseModel):
    from_city: str | None = Field(default=None, min_length=2, max_length=100)
    to_city: str | None = Field(default=None, min_length=2, max_length=100)
    travel_date: datetime | None = None
    buy_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    sell_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    notes: str | None = Field(default=None, max_length=3000)
    airline_pnr: str | None = Field(default=None, max_length=50)
    ticket_number: str | None = Field(default=None, max_length=50)
    status: Literal[
        "quoted",
        "booked",
        "issued",
        "cancelled",
        "refunded",
        "rebooked",
    ] | None = None

    @model_validator(mode="after")
    def validate_prices(self) -> "TicketRequestUpdate":
        if self.buy_price is not None and self.sell_price is not None:
            if self.sell_price < self.buy_price:
                raise ValueError("sell_price must be >= buy_price")
        return self


class TicketRequestOutput(BaseModel):
    id: int
    tracking_id: str
    customer_id: int
    customer_name_snapshot: str
    customer_phone_snapshot: str
    from_city: str
    to_city: str
    travel_date: datetime | None
    buy_price: Decimal
    sell_price: Decimal
    commission: Decimal
    currency: str
    status: str
    notes: str
    airline_pnr: str | None
    ticket_number: str | None
    created_by: int | None
    assigned_to: int | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None

    model_config = ConfigDict(from_attributes=True)

    @property
    def computed_commission(self) -> Decimal:
        return self.sell_price - self.buy_price


class TicketRequestPaymentCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency: str = "ETB"
    method: Literal["cash", "card", "bank_transfer", "mobile_money", "other"] = "cash"
    reference: str | None = Field(default=None, max_length=100)
    note: str = Field(default="", max_length=1000)
    received_at: datetime | None = None


class TicketRequestPaymentOutput(BaseModel):
    id: int
    ticket_id: int
    customer_id: int
    amount: Decimal
    currency: str
    method: str
    reference: str | None
    note: str
    received_by: int | None
    received_at: datetime
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TicketRequestFinancialSummary(BaseModel):
    ticket_id: int
    buy_price: Decimal
    sell_price: Decimal
    commission: Decimal
    total_paid: Decimal
    balance_due: Decimal
    currency: str = "ETB"


class TicketRequestStatusUpdate(BaseModel):
    status: Literal[
        "quoted",
        "booked",
        "issued",
        "cancelled",
        "refunded",
        "rebooked",
    ]
    note: str = Field(default="", max_length=2000)
