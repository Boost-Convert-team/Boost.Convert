PAYMENT_UNAVAILABLE_MESSAGE = "O pagamento online está indisponível agora. Tente de novo em instantes."


class BillingError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class PaymentUnavailableError(BillingError):
    def __init__(self, message: str = PAYMENT_UNAVAILABLE_MESSAGE) -> None:
        super().__init__(message)


class PaymentNotFoundError(BillingError):
    def __init__(self) -> None:
        super().__init__("Pagamento não encontrado.")


class CheckoutNotAllowedError(BillingError):
    pass
