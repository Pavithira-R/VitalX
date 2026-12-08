import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import completion

def test_hl7_parse_and_ack():
    msg="MSH|^~\\&|LIS|LAB|||20260812120000||ORU^R01|CTRL123|P|2.5\rPID|1||MRN123\r"
    parsed=completion.parse_hl7(msg)
    assert parsed["message_type"]=="ORU^R01"
    assert parsed["control_id"]=="CTRL123"
    ack=completion.hl7_ack(msg)
    assert "MSA|AA|CTRL123" in ack

def test_feature_seed_shape():
    assert len(completion.FHIR_SUPPORTED) >= 8
