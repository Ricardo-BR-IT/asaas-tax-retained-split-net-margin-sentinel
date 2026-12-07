import json
import hashlib
import hmac
import re
from datetime import datetime, date
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Any, Optional
from urllib.parse import urljoin

# Constants for Brazilian Federal Tax Retentions (PCC: PIS/COFINS/CSLL)
PCC_THRESHOLD = Decimal("215.05")
PCC_RATE = Decimal("0.0465")  # 4.65% (0.65% PIS + 3.0% COFINS + 1.0% CSLL)
IRRF_DEFAULT_RATE = Decimal("0.015")  # 1.5% for most B2B services
ASAAS_API_VERSION = "v3"

def to_decimal(value: Any) -> Decimal:
    """Safely converts input to Decimal for financial precision."""
    if value is None: return Decimal("0.00")
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

def calculate_pix_crc16(payload: str) -> str:
    """Computes CRC16-CCITT (0x1021) for PIX Copy-and-Paste compliance."""
    crc = 0xFFFF
    for char in payload:
        crc ^= (ord(char) << 8)
        for _ in range(8):
            if crc & 0x8000:
                crc = (crc << 1) ^ 0x1021
            else:
                crc <<= 1
            crc &= 0xFFFF
    return hex(crc).upper()[2:].zfill(4)

def get_asaas_client(tenant_ctx: Dict):
    """Optional authenticated client for Asaas API interactions."""
    access_token = tenant_ctx.get("access_token")
    if not access_token:
        return None
    try:
        import httpx
        return httpx.Client(
            base_url="https://api.asaas.com",
            headers={"access_token": access_token, "Content-Type": "application/json"}
        )
    except ImportError:
        return None

def calculate_federal_retentions(payload: Dict) -> Dict:
    """Computes PIS, COFINS, CSLL, and IRRF based on B2B service rules."""
    gross = to_decimal(payload.get("gross_invoice_amount", 0))
    is_b2b = payload.get("is_b2b_transaction", True)
    
    pcc_amount = Decimal("0.00")
    if is_b2b and gross > PCC_THRESHOLD and payload.get("apply_pcc_retention", True):
        pcc_amount = (gross * PCC_RATE).quantize(Decimal("0.01"))
        
    # IRRF logic based on service code (simplified for common B2B codes)
    irrf_rate = IRRF_DEFAULT_RATE
    if payload.get("service_type_code") in ["01.01", "17.05"]:
        irrf_rate = Decimal("0.015")
    irrf_amount = (gross * irrf_rate).quantize(Decimal("0.01")) if is_b2b and gross >= Decimal("666.67") else Decimal("0.00")
    
    net_after_taxes = gross - pcc_amount - irrf_amount
    return {
        "gross_amount": float(gross),
        "retentions": {
            "pcc": float(pcc_amount),
            "irrf": float(irrf_amount),
            "total_federal": float(pcc_amount + irrf_amount)
        },
        "net_after_taxes": float(net_after_taxes),
        "threshold_exceeded": gross > PCC_THRESHOLD
    }

def apply_tax_adjusted_split(payload: Dict) -> Dict:
    """Calculates split distribution after deducting MDR fees and federal taxes."""
    tax_data = calculate_federal_retentions(payload)
    gross = to_decimal(payload.get("gross_invoice_amount", 0))
    mdr_pct = to_decimal(payload.get("asaas_mdr_percentage", 0)) / Decimal("100")
    mdr_fixed = to_decimal(payload.get("asaas_mdr_fee_fixed", 0))
    
    asaas_fee = (gross * mdr_pct) + mdr_fixed
    net_available = to_decimal(tax_data["net_after_taxes"]) - asaas_fee
    
    splits = []
    total_split_allocated = Decimal("0.00")
    for recipient in payload.get("split_recipients", []):
        pct = to_decimal(recipient.get("fixed_percentage", 0)) / Decimal("100")
        # Split is calculated over the net available to protect platform margin
        amount = (net_available * pct).quantize(Decimal("0.01"))
        splits.append({
            "wallet_id": recipient.get("wallet_id"),
            "percentage": float(recipient.get("fixed_percentage")),
            "calculated_amount": float(amount)
        })
        total_split_allocated += amount
        
    return {
        "summary": tax_data,
        "asaas_fee": float(asaas_fee),
        "net_available_for_split": float(net_available),
        "splits": splits,
        "platform_net_margin": float(net_available - total_split_allocated)
    }

def audit_net_margin_leakage(payload: Dict) -> Dict:
    """Audits if current split configuration results in negative margins."""
    result = apply_tax_adjusted_split(payload)
    margin = Decimal(str(result["platform_net_margin"]))
    is_leaking = margin < 0
    
    return {
        "audit_timestamp": datetime.utcnow().isoformat(),
        "is_leaking": is_leaking,
        "margin_value": float(margin),
        "risk_level": "CRITICAL" if is_leaking else "SAFE",
        "recommendation": "Reduce split percentages or increase gross price" if is_leaking else "Margin healthy"
    }

def execute_action(action: str, payload: Dict, tenant_ctx: Dict) -> Dict:
    """Main entry point for executing sentinel logic."""
    try:
        if action == "calculate_federal_retentions":
            return {"status": "success", "data": calculate_federal_retentions(payload)}
        elif action == "apply_tax_adjusted_split":
            return {"status": "success", "data": apply_tax_adjusted_split(payload)}
        elif action == "audit_net_margin_leakage":
            return {"status": "success", "data": audit_net_margin_leakage(payload)}
        else:
            return {"status": "error", "message": f"Unknown action: {action}"}
    except Exception as e:
        return {"status": "error", "message": str(e)}

def handle_webhook(event_type: str, payload: Dict, tenant_ctx: Dict) -> Dict:
    """Processes Asaas webhooks and triggers tax/split recalculations."""
    # Mapping Asaas v3 events to sentinel actions
    event_map = {
        "PAYMENT_CREATED": "calculate_federal_retentions",
        "PAYMENT_RECEIVED": "apply_tax_adjusted_split",
        "PAYMENT_OVERDUE": "audit_net_margin_leakage"
    }
    
    action = event_map.get(event_type)
    if not action:
        return {"handled": False, "reason": "Unsupported event type"}
    
    # Extracting relevant data from Asaas payload structure
    payment = payload.get("payment", payload)
    processed_payload = {
        "gross_invoice_amount": payment.get("value"),
        "service_type_code": payment.get("externalReference", "01.01"),
        "is_b2b_transaction": True,
        "split_recipients": payment.get("split", []),
        "asaas_mdr_fee_fixed": 0.99,
        "asaas_mdr_percentage": 1.99,
        "apply_pcc_retention": True
    }
    
    result = execute_action(action, processed_payload, tenant_ctx)
    
    return {
        "handled": True,
        "event_type": event_type,
        "action_taken": action,
        "result": result,
        "sentinel_id": hashlib.sha256(f"{event_type}-{datetime.now()}".encode()).hexdigest()[:12]
    }