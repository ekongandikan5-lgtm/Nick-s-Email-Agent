from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Groq
    groq_api_key: str = ""

    # Apify
    apify_api_key: str = ""

    # Hunter.io
    hunter_api_key: str = ""

    # Brevo
    brevo_api_key: str = ""
    brevo_sender_name: str = "Your Name"
    brevo_sender_email: str = "you@yourdomain.com"

    # Gmail (campaign sending)
    gmail_address: str = ""
    gmail_app_password: str = ""
    gmail_sender_name: str = "Your Name"

    # Slack
    slack_bot_token: str = ""
    slack_signing_secret: str = ""
    slack_approval_channel: str = "C0BAFD1G204"
    slack_alerts_channel: str = "C0BAFD40A68"

    # Database
    database_url: str = "sqlite:///./email_agent.db"

    # App
    app_env: str = "development"
    app_base_url: str = "http://localhost:8000"
    log_level: str = "INFO"
# Auth
    session_secret: str = "dev-secret-change-me-in-production"
    session_cookie_name: str = "ea_session"
    session_max_age_seconds: int = 60 * 60 * 24 * 14
    magic_link_ttl_seconds: int = 60 * 15

    # Resend (magic links)
    resend_api_key: str = ""
    resend_from: str = "Email Agent <login@yourdomain.com>"
    # Dry-run mode
    dry_run: bool = False

    @property
    def slack_enabled(self) -> bool:
        return bool(self.slack_bot_token) and not self.dry_run

    @property
    def groq_enabled(self) -> bool:
        return bool(self.groq_api_key)

    @property
    def apify_enabled(self) -> bool:
        return bool(self.apify_api_key)

settings = Settings()