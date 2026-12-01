package payments

import "testing"

func TestExtractOrderCodeAndParseOCRResponse(t *testing.T) {
	if got := ExtractOrderCode("Chuyen khoan DH0042 nhe", ""); got != "DH-0042" {
		t.Fatalf("ExtractOrderCode = %q, want DH-0042", got)
	}

	ex, err := ParseOCRResponse("```json\n{\"is_receipt\":true,\"is_readable\":true,\"tx_ref\":\"FT123\",\"amount\":1890000,\"memo\":\"DH-0042\"}\n```")
	if err != nil {
		t.Fatalf("ParseOCRResponse: %v", err)
	}
	if !ex.IsReceipt || !ex.IsReadable || ex.Amount == nil || *ex.Amount != 1890000 {
		t.Fatalf("unexpected extraction: %+v", ex)
	}
}
