from backend.services.gateway import PaymentGateway
from backend.services.webhook import WebhookService

gateway = PaymentGateway()
webhook_sender = WebhookService()
