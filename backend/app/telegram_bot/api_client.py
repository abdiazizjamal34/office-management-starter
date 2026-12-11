
import httpx


class PlatformAPI:
    def __init__(
        self,
        base_url: str,
        bot_secret: str = "",
        timeout: float = 10.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.bot_secret = bot_secret.strip()
        self.timeout = timeout

    def _headers(self) -> dict:
        if not self.bot_secret:
            raise RuntimeError("Telegram bot secret is not configured")

        return {"X-Platform-Bot-Secret": self.bot_secret}

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        payload: dict | None = None,
        authenticated: bool = True,
    ):
        headers = self._headers() if authenticated else {}

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.request(
                method,
                f"{self.base_url}{path}",
                params=params,
                json=payload,
                headers=headers,
            )
            response.raise_for_status()

            if not response.content:
                return {}

            return response.json()

    async def health(self) -> dict:
        return await self._request(
            "GET",
            "/health",
            authenticated=False,
        )

    async def verify_telegram_link(
        self,
        code: str,
        telegram_id: int,
        telegram_username: str | None = None,
    ) -> dict:
        return await self._request(
            "POST",
            "/api/telegram/verify-link",
            payload={
                "code": code,
                "telegram_id": telegram_id,
                "telegram_username": telegram_username,
            },
        )

    async def get_telegram_profile(self, telegram_id: int) -> dict:
        return await self._request(
            "GET",
            f"/api/telegram/me/{telegram_id}",
        )

    async def get_bot_context(self, telegram_id: int) -> dict:
        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/context",
        )

    async def get_services(self, telegram_id: int) -> list:
        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/services",
        )

    async def get_departments(self, telegram_id: int) -> list:
        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/departments",
        )

    async def get_staff(self, telegram_id: int) -> list:
        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/staff",
        )

    async def create_staff(self, telegram_id: int, staff: dict) -> dict:
        return await self._request(
            "POST",
            f"/api/telegram/bot/{telegram_id}/staff",
            payload=staff,
        )

    async def update_staff_telegram_username(
        self,
        telegram_id: int,
        staff_user_id: int,
        telegram_username: str,
    ) -> dict:
        return await self._request(
            "PATCH",
            f"/api/telegram/bot/{telegram_id}/staff/{staff_user_id}/telegram-username",
            payload={"telegram_username": telegram_username},
        )

    async def claim_staff_invitation(
        self,
        token: str,
        telegram_id: int,
        telegram_username: str | None = None,
    ) -> dict:
        return await self._request(
            "POST",
            "/api/telegram/staff-invitations/claim",
            payload={
                "token": token,
                "telegram_id": telegram_id,
                "telegram_username": telegram_username,
            },
        )

    async def get_customers(
        self,
        telegram_id: int,
        search: str | None = None,
        limit: int = 20,
    ) -> list:
        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/customers",
            params={"search": search, "limit": limit},
        )

    async def create_customer(
        self,
        telegram_id: int,
        full_name: str,
        phone: str,
        email: str | None = None,
    ) -> dict:
        return await self._request(
            "POST",
            f"/api/telegram/bot/{telegram_id}/customers",
            payload={
                "full_name": full_name,
                "phone": phone,
                "email": email or None,
            },
        )

    async def get_service_requests(
        self,
        telegram_id: int,
        request_status: str | None = None,
        customer_phone: str | None = None,
        limit: int = 20,
    ) -> list:
        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/service-requests",
            params={
                "status": request_status,
                "customer_phone": customer_phone,
                "limit": limit,
            },
        )

    async def create_service_request(
        self,
        telegram_id: int,
        customer_id: int,
        service_id: int,
        quoted_price: str,
        notes: str = "",
        assigned_to: int | None = None,
        from_city: str | None = None,
        to_city: str | None = None,
        buy_price: str | None = None,
        sell_price: str | None = None,
    ) -> dict:
        payload = {
            "customer_id": customer_id,
            "service_id": service_id,
            "assigned_to": assigned_to,
            "notes": notes,
            "quoted_price": quoted_price,
        }
        if from_city:
            payload["from_city"] = from_city
        if to_city:
            payload["to_city"] = to_city
        if buy_price is not None:
            payload["buy_price"] = buy_price
        if sell_price is not None:
            payload["sell_price"] = sell_price

        return await self._request(
            "POST",
            f"/api/telegram/bot/{telegram_id}/service-requests",
            payload=payload,
        )

    async def get_service_request(
        self,
        telegram_id: int,
        request_id: int,
    ) -> dict:
        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/service-requests/{request_id}",
        )

    async def update_request_status(
        self,
        telegram_id: int,
        request_id: int,
        new_status: str,
        note: str = "",
    ) -> dict:
        return await self._request(
            "PATCH",
            f"/api/telegram/bot/{telegram_id}/service-requests/{request_id}/status",
            payload={
                "status": new_status,
                "note": note,
            },
        )


    async def create_service(
        self,
        telegram_id: int,
        name: str,
        description: str,
        base_price: str,
        category: str = "facilitation",
        buy_price: str | None = None,
        sell_price: str | None = None,
        estimated_days: int | None = None,
    ) -> dict:
        payload = {
            "name": name,
            "description": description,
            "category": category,
            "base_price": base_price,
            "estimated_days": estimated_days,
        }
        if buy_price is not None:
            payload["buy_price"] = buy_price
        if sell_price is not None:
            payload["sell_price"] = sell_price

        return await self._request(
            "POST",
            f"/api/telegram/bot/{telegram_id}/services",
            payload=payload,
        )


    async def update_service(
        self,
        telegram_id: int,
        service_id: int,
        updates: dict,
    ) -> dict:
        return await self._request(
            "PATCH",
            f"/api/telegram/bot/{telegram_id}/services/{service_id}",
            payload=updates,
        )

    # Ticketing
    async def update_service_request_ticketing(
        self,
        telegram_id: int,
        request_id: int,
        ticket_number: str,
        buy_price: str,
        sell_price: str,
        invoice_ref: str | None = None,
    ) -> dict:
        return await self._request(
            "PATCH",
            f"/api/telegram/bot/{telegram_id}/service-requests/{request_id}/ticketing",
            payload={
                "ticket_number": ticket_number,
                "buy_price": buy_price,
                "sell_price": sell_price,
                "invoice_ref": invoice_ref,
            },
        )

    # Payments
    async def create_service_request_payment(
        self,
        telegram_id: int,
        request_id: int,
        amount: str,
        payment_type: str,
        payment_method: str = "cash",
        reference: str | None = None,
    ) -> dict:
        return await self._request(
            "POST",
            f"/api/telegram/bot/{telegram_id}/service-requests/{request_id}/payments",
            payload={
                "amount": amount,
                "payment_type": payment_type,
                "payment_method": payment_method,
                "reference": reference,
            },
        )

    async def get_service_request_payments(
        self,
        telegram_id: int,
        request_id: int,
    ) -> list:
        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/service-requests/{request_id}/payments",
        )

    async def get_financial_summary(
        self,
        telegram_id: int,
        request_id: int,
    ) -> dict:
        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/service-requests/{request_id}/financial-summary",
        )

    async def get_service_request_progress(
        self,
        telegram_id: int,
        request_id: int,
    ) -> dict:
        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/service-requests/{request_id}/progress",
        )

    # Service creation with category and pricing
    async def create_service(
        self,
        telegram_id: int,
        name: str,
        description: str,
        category: str,
        base_price: str,
        buy_price: str | None = None,
        sell_price: str | None = None,
        estimated_days: int | None = None,
    ) -> dict:
        payload = {
            "name": name,
            "description": description,
            "category": category,
            "base_price": base_price,
            "estimated_days": estimated_days,
        }
        if buy_price is not None:
            payload["buy_price"] = buy_price
        if sell_price is not None:
            payload["sell_price"] = sell_price

        return await self._request(
            "POST",
            f"/api/telegram/bot/{telegram_id}/services",
            payload=payload,
        )

    # ===== TICKET REQUESTS (Standalone) =====

    async def get_ticket_requests(
        self,
        telegram_id: int,
        status: str | None = None,
        customer_id: int | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list:
        params = {"limit": limit, "offset": offset}
        if status:
            params["status"] = status
        if customer_id:
            params["customer_id"] = customer_id

        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/ticket-requests",
            params=params,
        )

    async def create_ticket_request(
        self,
        telegram_id: int,
        customer_id: int,
        from_city: str,
        to_city: str,
        buy_price: str,
        sell_price: str,
        travel_date: str | None = None,
        notes: str = "",
        airline_pnr: str | None = None,
        ticket_number: str | None = None,
    ) -> dict:
        payload = {
            "customer_id": customer_id,
            "from_city": from_city,
            "to_city": to_city,
            "buy_price": buy_price,
            "sell_price": sell_price,
            "notes": notes,
        }
        if travel_date:
            payload["travel_date"] = travel_date
        if airline_pnr:
            payload["airline_pnr"] = airline_pnr
        if ticket_number:
            payload["ticket_number"] = ticket_number

        return await self._request(
            "POST",
            f"/api/telegram/bot/{telegram_id}/ticket-requests",
            payload=payload,
        )

    async def get_ticket_request(
        self,
        telegram_id: int,
        ticket_id: int,
    ) -> dict:
        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/ticket-requests/{ticket_id}",
        )

    async def update_ticket_request(
        self,
        telegram_id: int,
        ticket_id: int,
        updates: dict,
    ) -> dict:
        return await self._request(
            "PATCH",
            f"/api/telegram/bot/{telegram_id}/ticket-requests/{ticket_id}",
            payload=updates,
        )

    async def update_ticket_request_status(
        self,
        telegram_id: int,
        ticket_id: int,
        new_status: str,
        note: str = "",
    ) -> dict:
        return await self._request(
            "PATCH",
            f"/api/telegram/bot/{telegram_id}/ticket-requests/{ticket_id}/status",
            payload={"status": new_status, "note": note},
        )

    async def get_ticket_financial_summary(
        self,
        telegram_id: int,
        ticket_id: int,
    ) -> dict:
        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/ticket-requests/{ticket_id}/financial-summary",
        )

    async def create_ticket_request_payment(
        self,
        telegram_id: int,
        ticket_id: int,
        amount: str,
        method: str = "cash",
        currency: str = "ETB",
        reference: str | None = None,
        note: str = "",
        received_at: str | None = None,
    ) -> dict:
        payload = {
            "amount": amount,
            "currency": currency,
            "method": method,
            "note": note,
        }
        if reference:
            payload["reference"] = reference
        if received_at:
            payload["received_at"] = received_at

        return await self._request(
            "POST",
            f"/api/telegram/bot/{telegram_id}/ticket-requests/{ticket_id}/payments",
            payload=payload,
        )

    async def get_ticket_request_payments(
        self,
        telegram_id: int,
        ticket_id: int,
    ) -> list:
        return await self._request(
            "GET",
            f"/api/telegram/bot/{telegram_id}/ticket-requests/{ticket_id}/payments",
        )
