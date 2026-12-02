package business

import "testing"

// Câu chốt đơn tự nhiên kèm phương thức thanh toán (QA sheet TC-035/TC-036) phải được coi là xác nhận;
// các câu phủ định, hỏi lại, đổi số lượng hay hẹn sau vẫn bị chặn.
func TestIsExplicitUserConfirmationPaymentTail(t *testing.T) {
	cases := map[string]bool{
		"Đúng rồi, xác nhận chốt đơn và tạo mã QR chuyển khoản giúp mình": true,
		"Chốt đơn này thanh toán COD khi nhận hàng giúp mình":             true,
		"chốt đơn thanh toán chuyển khoản nhé":                            true,
		"xác nhận đặt đơn, thanh toán khi nhận hàng":                      true,
		"ok chốt đơn và gửi mã qr giúp mình":                              true,
		"dung roi, xac nhan chot don va tao ma qr chuyen khoan giup minh": true,
		"chot don nay thanh toan cod khi nhan hang giup minh":             true,

		"chưa chốt đơn, thanh toán COD sau nhé":            false,
		"không chốt đơn thanh toán COD đâu":                false,
		"chốt đơn thanh toán COD được không":               false,
		"chốt đơn thanh toán COD?":                         false,
		"chốt đơn 2 cái thanh toán COD":                    false,
		"chốt đơn nhưng đổi địa chỉ, thanh toán COD":       false,
		"thanh toán COD khi nhận hàng":                     false,
		"chốt đơn thanh toán COD và giao sang tuần sau":    false,
		"tạo mã QR chuyển khoản giúp mình để mình xem thử": false,
	}
	for in, want := range cases {
		if got := IsExplicitUserConfirmation(in); got != want {
			t.Errorf("IsExplicitUserConfirmation(%q) = %v, want %v", in, got, want)
		}
	}
}
