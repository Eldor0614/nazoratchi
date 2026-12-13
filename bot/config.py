from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    bot_token: str
    database_url: str

    timezone: str = "Asia/Tashkent"
    log_level: str = "INFO"

    # Antivirus: ClamAV's clamd. docker-compose.yml sets the host to its "clamav" container; empty turns
    # the antivirus off (files are then checked by name only).
    clamav_host: str = ""
    clamav_port: int = 3310
    # Documents up to this size are checked. Telegram lets bots download at most 20 MB.
    scan_max_mb: int = Field(default=20, ge=1, le=20)
    # Files and links a user may send to the bot to check, per calendar month, without a subscription.
    free_checks: int = Field(default=3, ge=0)

    # ---- subscription and payments (Payme and Click, in so'm) ----
    # Prices of the plans in so'm.
    price_3m: int = Field(default=11990, ge=1000)
    price_6m: int = Field(default=20990, ge=1000)
    # Payme merchant (business.payme.uz): cashbox id and key. PAYME_TEST uses the Payme sandbox checkout.
    payme_merchant_id: str = ""
    payme_key: str = ""
    payme_test: bool = False
    # Name of the account field set in the Payme cashbox ("order_id" by default).
    payme_account_field: str = "order_id"
    # Click merchant (merchant.click.uz): service id, merchant id and secret key.
    click_service_id: str = ""
    click_merchant_id: str = ""
    click_secret_key: str = ""
    # Card-to-card transfer with a receipt, checked by hand: the card the users pay to, the name on it,
    # and the Telegram ids of who gets the receipts and confirms them (they never pay themselves).
    card_number: str = ""
    card_holder: str = ""
    admin_user_ids: str = ""
    # Payme and Click call the bot at https://PUBLIC_DOMAIN/pay/payme and /pay/click (Caddy adds HTTPS).
    public_domain: str = ""
    web_port: int = 8080
    # Telegram ids that use the bot without paying (the owner, testers), comma separated.
    free_user_ids: str = ""
    # The support account users write to (/support, /help, payment problems). Empty: no contact is shown.
    support_username: str = "nazoratchi_support"

    @property
    def payme_on(self) -> bool:
        return bool(self.payme_merchant_id and self.payme_key)

    @property
    def click_on(self) -> bool:
        return bool(self.click_service_id and self.click_merchant_id and self.click_secret_key)

    @property
    def webapp_on(self) -> bool:
        """The connect guide mini app needs HTTPS, i.e. PUBLIC_DOMAIN (Caddy)."""
        return bool(self.public_domain.strip())

    def webapp_url(self, lang: str) -> str:
        return f"https://{self.public_domain.strip()}/app/connect?lang={lang}"

    @property
    def admin_ids(self) -> list[int]:
        return _ids(self.admin_user_ids)

    @property
    def card_on(self) -> bool:
        return bool(self.card_number.strip() and self.admin_ids)

    @property
    def paywall(self) -> bool:
        """Protection needs a subscription only once a way to pay is set up; until then the bot is free."""
        return self.payme_on or self.click_on or self.card_on

    @property
    def free_ids(self) -> set[int]:
        return set(_ids(self.free_user_ids)) | set(self.admin_ids)


def _ids(value: str) -> list[int]:
    return [int(x) for x in value.replace(" ", "").split(",") if x.lstrip("-").isdigit()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
