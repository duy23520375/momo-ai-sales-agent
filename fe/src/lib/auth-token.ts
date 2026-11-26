/** Token đăng nhập khách hàng (Bearer) lưu localStorage — tách riêng để sse.ts và auth.ts cùng dùng. */
export const AUTH_TOKEN_KEY = "techdesk_auth_token";

export function readAuthToken(): string {
  if (typeof window === "undefined") {
    return "";
  }
  try {
    return window.localStorage.getItem(AUTH_TOKEN_KEY) ?? "";
  } catch {
    return "";
  }
}

export function writeAuthToken(token: string): void {
  try {
    if (token) {
      window.localStorage.setItem(AUTH_TOKEN_KEY, token);
    } else {
      window.localStorage.removeItem(AUTH_TOKEN_KEY);
    }
  } catch {
    // Trình duyệt chặn localStorage: phiên đăng nhập chỉ sống trong tab hiện tại.
  }
}
