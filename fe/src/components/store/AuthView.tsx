"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { ArrowRight, Bot, MapPin, PackageSearch, ShieldCheck, Sparkles } from "lucide-react";
import { motion } from "motion/react";

import { auth, safeNextPath, useAuth } from "@/lib/auth";

import { AuroraBackdrop } from "./effects";
import { FormAlert, PasswordField, SubmitButton, TextField } from "./form-fields";
import { useReducedMotionSafe } from "./Reveal";

type Mode = "login" | "register";

const VN_PHONE_RE = /^(?:\+?84|0)[35789]\d{8}$/;

const BENEFITS = [
  {
    icon: Bot,
    title: "Trợ lý AI nhớ anh/chị",
    text: "Không phải nhập lại tên, số điện thoại hay địa chỉ mỗi lần chốt đơn — chỉ cần xác nhận.",
  },
  {
    icon: PackageSearch,
    title: "Theo dõi mọi đơn hàng",
    text: "Xem trạng thái thanh toán, giao hàng và bảo hành của từng đơn ở một nơi.",
  },
  {
    icon: MapPin,
    title: "Địa chỉ giao hàng mặc định",
    text: "Lưu một lần, dùng cho mọi đơn. Muốn giao nơi khác chỉ cần nói với trợ lý.",
  },
];

function cleanPhone(raw: string): string {
  return raw.replace(/[\s.\-()]/g, "");
}

export function AuthView({ mode }: { mode: Mode }) {
  const router = useRouter();
  const params = useSearchParams();
  const next = safeNextPath(params.get("next"));
  const session = useAuth();
  const reduce = useReducedMotionSafe();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const isLogin = mode === "login";
  const switchHref = `${isLogin ? "/dang-ky" : "/dang-nhap"}${
    params.get("next") ? `?next=${encodeURIComponent(next)}` : ""
  }`;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const phone = cleanPhone(String(form.get("phone") ?? ""));
    const password = String(form.get("password") ?? "");
    const errors: Record<string, string> = {};
    if (!VN_PHONE_RE.test(phone)) {
      errors.phone = "Số điện thoại gồm 10 số, ví dụ 0901234567.";
    }
    if (!isLogin && password.length < 8) {
      errors.password = "Mật khẩu cần tối thiểu 8 ký tự.";
    }
    if (!isLogin && !String(form.get("name") ?? "").trim()) {
      errors.name = "Vui lòng nhập họ tên.";
    }
    setFieldErrors(errors);
    setError(null);
    if (Object.keys(errors).length > 0) {
      return;
    }

    setPending(true);
    try {
      if (isLogin) {
        await auth.login(phone, password);
      } else {
        await auth.register({
          name: String(form.get("name") ?? "").trim(),
          phone,
          password,
          email: String(form.get("email") ?? "").trim() || undefined,
          address: String(form.get("address") ?? "").trim() || undefined,
        });
      }
      router.replace(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Có lỗi xảy ra, anh/chị thử lại giúp em.");
      setPending(false);
    }
  }

  return (
    <div className="relative isolate mx-auto max-w-6xl px-4 pt-24 pb-16 sm:px-8 sm:pt-28">
      <AuroraBackdrop className="inset-auto top-0 left-1/2 h-[520px] w-screen -translate-x-1/2" />

      <div className="grid grid-cols-1 items-start gap-6 md:grid-cols-2 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] lg:gap-10">
        <motion.section
          initial={{ opacity: 0, y: reduce ? 0 : 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4, ease: [0.23, 1, 0.32, 1] }}
          className="edge-glow relative rounded-3xl bg-[var(--surface)]/85 p-5 backdrop-blur-xl sm:p-8"
          aria-labelledby="auth-title"
        >
          <p className="flex items-center gap-3 text-[13px] font-medium text-[var(--ink-dim)]">
            <span
              aria-hidden="true"
              className="h-px w-10 bg-gradient-to-r from-[var(--neon-pink)] to-[var(--neon-violet)]"
            />
            Tài khoản TechDesk
          </p>
          <h1
            id="auth-title"
            className="font-display mt-3 text-3xl font-extrabold tracking-[-0.025em] text-[var(--ink)] sm:text-4xl"
          >
            {isLogin ? "Đăng nhập" : "Tạo tài khoản"}
          </h1>
          <p className="mt-2 text-[15px] leading-relaxed text-[var(--ink-dim)]">
            {isLogin
              ? "Chào mừng anh/chị quay lại. Đăng nhập để trợ lý AI tư vấn đúng theo hồ sơ của mình."
              : "Chỉ mất 30 giây. Lần sau chốt đơn, trợ lý AI tự điền sẵn thông tin để anh/chị xác nhận."}
          </p>

          {session.status === "authed" ? (
            <div className="mt-6 space-y-4">
              <FormAlert tone="success">
                Anh/chị đang đăng nhập với tên <strong>{session.customer.name}</strong>.
              </FormAlert>
              <div className="flex flex-wrap gap-3">
                <Link
                  href={next}
                  className="press inline-flex h-11 items-center gap-2 rounded-full bg-[var(--plum)] px-5 text-sm font-semibold text-white hover:bg-[var(--plum-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
                >
                  Tiếp tục
                  <ArrowRight className="size-4" aria-hidden="true" />
                </Link>
                <button
                  type="button"
                  onClick={() => auth.logout()}
                  className="press inline-flex h-11 items-center rounded-full border border-[var(--line-strong)] px-5 text-sm font-semibold text-[var(--ink)] hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum)]"
                >
                  Dùng tài khoản khác
                </button>
              </div>
            </div>
          ) : (
            <form noValidate onSubmit={handleSubmit} className="mt-6 space-y-4">
              {error ? <FormAlert tone="error">{error}</FormAlert> : null}
              {!isLogin ? (
                <TextField
                  name="name"
                  label="Họ và tên"
                  autoComplete="name"
                  placeholder="Nguyễn Văn An"
                  maxLength={120}
                  required
                  error={fieldErrors.name}
                />
              ) : null}
              <TextField
                name="phone"
                label="Số điện thoại"
                type="tel"
                inputMode="tel"
                autoComplete="tel"
                placeholder="0901234567"
                maxLength={20}
                required
                error={fieldErrors.phone}
              />
              {!isLogin ? (
                <div className="grid grid-cols-[minmax(0,1fr)] gap-4 sm:grid-cols-2">
                  <TextField
                    name="email"
                    label="Email"
                    type="email"
                    autoComplete="email"
                    placeholder="ban@congty.vn"
                    maxLength={255}
                    optional
                  />
                  <TextField
                    name="address"
                    label="Địa chỉ giao hàng"
                    autoComplete="street-address"
                    placeholder="Số nhà, đường, quận…"
                    maxLength={500}
                    optional
                  />
                </div>
              ) : null}
              <PasswordField
                name="password"
                label="Mật khẩu"
                autoComplete={isLogin ? "current-password" : "new-password"}
                placeholder={isLogin ? "Nhập mật khẩu" : "Tạo mật khẩu"}
                maxLength={128}
                required
                hint={isLogin ? undefined : "Tối thiểu 8 ký tự."}
                error={fieldErrors.password}
              />
              <SubmitButton pending={pending} className="w-full">
                {isLogin ? "Đăng nhập" : "Tạo tài khoản"}
              </SubmitButton>
              <p className="text-center text-sm text-[var(--ink-dim)]">
                {isLogin ? "Chưa có tài khoản? " : "Đã có tài khoản? "}
                <Link
                  href={switchHref}
                  className="rounded font-semibold text-[var(--plum)] underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
                >
                  {isLogin ? "Đăng ký ngay" : "Đăng nhập"}
                </Link>
              </p>
            </form>
          )}
        </motion.section>

        <aside
          aria-label="Quyền lợi khi có tài khoản"
          className="theme-dark relative isolate overflow-hidden rounded-3xl bg-[var(--panel)] p-6 text-[var(--ink)] sm:p-8"
        >
          <AuroraBackdrop dense />
          <div className="relative">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--plum-border)] bg-[var(--plum-soft)] px-3 py-1 text-xs font-semibold text-[var(--plum-bright)]">
              <Sparkles className="size-3.5" aria-hidden="true" />
              Mua sắm nhanh hơn với AI
            </span>
            <h2 className="font-display mt-4 text-2xl leading-tight font-extrabold tracking-[-0.02em] text-balance sm:text-3xl">
              Một tài khoản, <span className="text-neon">trợ lý hiểu ý ngay từ câu đầu.</span>
            </h2>
            <ul className="mt-6 space-y-4">
              {BENEFITS.map(({ icon: Icon, title, text }) => (
                <li key={title} className="flex gap-3.5">
                  <span className="flex size-10 shrink-0 items-center justify-center rounded-xl border border-[var(--line)] bg-[rgb(var(--tint)/0.05)] text-[var(--plum-bright)]">
                    <Icon className="size-[18px]" aria-hidden="true" />
                  </span>
                  <div>
                    <p className="text-[15px] font-semibold">{title}</p>
                    <p className="mt-0.5 text-[13.5px] leading-relaxed text-[var(--ink-dim)]">
                      {text}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
            <p className="mt-6 flex items-center gap-2 border-t border-[var(--line)] pt-5 text-[13px] text-[var(--ink-dim)]">
              <ShieldCheck className="size-4 shrink-0 text-[var(--success)]" aria-hidden="true" />
              Mật khẩu được mã hóa một chiều, shop không đọc được.
            </p>
          </div>
        </aside>
      </div>
    </div>
  );
}
