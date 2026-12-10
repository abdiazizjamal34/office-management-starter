from datetime import date, datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal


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
    price: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    estimated_days: int | None = Field(default=None, ge=0)


class ServiceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=3000)
    price: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )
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
    price: Decimal
    currency: str
    estimated_days: int | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    requirements: list[ServiceRequirementOutput] = Field(default_factory=list)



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


class ServiceRequestStatusUpdate(BaseModel):
    status: Literal[
        "in_progress",
        "ready",
        "completed",
        "cancelled",
    ]
    note: str = Field(default="", max_length=2000)
