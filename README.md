# Asaas Tax-Retained Split & Net Margin Sentinel (ASAAS)

Automates the calculation of federal tax retentions (PIS/COFINS/CSLL/IRRF) for service invoices above R$ 215,05, adjusting dynamic splits based on the net amount after MDR fees and legal withholdings.

- **Live Cloud Console & OAuth Install:** https://www.cronorio.com.br/platform-hub/apps/asaas/asaas-tax-retained-split-net-margin-sentinel
- **REST Execution Endpoint:** `https://www.cronorio.com.br/platform-hub/api/asaas/asaas-tax-retained-split-net-margin-sentinel/execute`
- **Webhook Receiver:** `https://www.cronorio.com.br/platform-hub/webhooks/asaas/asaas-tax-retained-split-net-margin-sentinel`
- **Commercial License (Stripe / PIX):** https://www.cronorio.com.br/venture-studio/apps/asaas-tax-retained-split-net-margin-sentinel/checkout.php?plan=Pro&amount=79

## Run Tests Locally
```bash
pytest test_handler.py -v
```
