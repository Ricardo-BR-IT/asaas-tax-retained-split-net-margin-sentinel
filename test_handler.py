import pytest
from decimal import Decimal
from handler import execute_action, handle_webhook

@pytest.fixture
def base_payload():
    return {
        "gross_invoice_amount": 5000.0,
        "service_type_code": "01.01",
        "is_b2b_transaction": True,
        "split_recipients": [{"wallet_id": "wallet_667788", "fixed_percentage": 20.0}],
        "asaas_mdr_fee_fixed": 0.99,
        "asaas_mdr_percentage": 1.99,
        "apply_pcc_retention": True
    }

def test_calculate_federal_retentions_invariants(base_payload):
    """Test primary action with standard B2B payload."""
    response = execute_action("calculate_federal_retentions", base_payload, {})
    assert response["status"] == "success"
    data = response["data"]
    
    # PCC: 5000 * 0.0465 = 232.50
    # IRRF: 5000 * 0.015 = 75.00
    assert data["retentions"]["pcc"] == 232.50
    assert data["retentions"]["irrf"] == 75.00
    assert data["retentions"]["total_federal"] == 307.50
    assert data["net_after_taxes"] == 4692.50
    assert data["threshold_exceeded"] is True

def test_secondary_actions_edge_cases():
    """Test split and audit logic with edge-case values."""
    payload = {
        "gross_invoice_amount": 100.0,  # Below PCC threshold
        "is_b2b_transaction": True,
        "split_recipients": [{"wallet_id": "w1", "fixed_percentage": 50.0}],
        "asaas_mdr_fee_fixed": 0.0,
        "asaas_mdr_percentage": 0.0
    }
    
    # Test split calculation
    split_res = execute_action("apply_tax_adjusted_split", payload, {})
    assert split_res["status"] == "success"
    assert split_res["data"]["net_available_for_split"] == 100.0
    assert split_res["data"]["splits"][0]["calculated_amount"] == 50.0
    
    # Test audit leakage (healthy margin)
    audit_res = execute_action("audit_net_margin_leakage", payload, {})
    assert audit_res["data"]["is_leaking"] is False
    assert audit_res["data"]["risk_level"] == "SAFE"

def test_handle_webhook_integration():
    """Test webhook processing flow."""
    webhook_payload = {
        "payment": {
            "value": 1000.0,
            "externalReference": "17.05",
            "split": [{"wallet_id": "w1", "fixed_percentage": 10.0}]
        }
    }
    response = handle_webhook("PAYMENT_RECEIVED", webhook_payload, {})
    
    assert response["handled"] is True
    assert response["action_taken"] == "apply_tax_adjusted_split"
    assert "sentinel_id" in response
    assert response["result"]["status"] == "success"

def test_boundary_and_invalid_values():
    """Test resilience against zero, negative, and unknown inputs."""
    # Zero values
    zero_payload = {"gross_invoice_amount": 0.0}
    res = execute_action("calculate_federal_retentions", zero_payload, {})
    assert res["data"]["net_after_taxes"] == 0.0
    
    # Unknown action
    res_unknown = execute_action("INVALID_ACTION", {}, {})
    assert res_unknown["status"] == "error"
    assert "Unknown action" in res_unknown["message"]
    
    # Unsupported webhook
    res_hook = handle_webhook("UNKNOWN_EVENT", {}, {})
    assert res_hook["handled"] is False
    
    # Negative gross (should handle gracefully via to_decimal)
    neg_payload = {"gross_invoice_amount": -100.0}
    res_neg = execute_action("calculate_federal_retentions", neg_payload, {})
    assert res_neg["status"] == "success"
    assert res_neg["data"]["gross_amount"] == -100.0