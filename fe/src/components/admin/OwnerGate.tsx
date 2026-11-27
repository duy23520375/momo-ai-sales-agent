"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { ArrowLeft, KeyRound, ShieldCheck, Sparkles, Store } from "lucide-react";

import { AuroraBackdrop } from "@/components/store/effects";
import { FormAlert, PasswordField, SubmitButton, TextField } from "@/components/store/form-fields";
import { Logo } from "@/components/store/SiteHeader";
import { ThemeToggle } from "@/components/store/ThemeToggle";
import { ownerAdmin } from "@/lib/admin";
import type { OwnerAuthConfig } from "@/lib/types";

export function OwnerGate() {
  const [config, setConfig] = useState<OwnerAuthConfig | null>(null);
  const [username, setUsername] = useState("0909000999");
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState<"login" | "demo" | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    ownerAdmin
      .fetchAuthConfig(controller.signal)
      .then((cfg) => {
        setConfig(cfg);
        if (cfg.owner_username_hint) {
          setUsername(cfg.owner_username_hint);
        }
      })
      .catch(() => {
        // Giữ form mặc định nếu mất kết nối tạm thời
      });
    return () => controller.abort();
  }, []);

  async function handleCredentialSubmit(e: FormEvent) {
    e.preventDefault();
    if (!username.trim() || !password) {
      setError("Vui lòng nhập đầy đủ tài khoản và mật khẩu Chủ shop.");
      return;
    }
    setPending("login");
    setError(null);
    try {
      await ownerAdmin.login(username.trim(), password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Đăng nhập Chủ shop thất bại.");
    } finally {
      setPending(null);
    }
  }

  async function handleDemoEnter() {
    setPending("demo");
    setError(null);
    try {
      await ownerAdmin.demoLogin();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không vào nhanh được chế độ demo.");
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="relative isolate flex min-h-dvh flex-col">
      <AuroraBackdrop className="inset-auto top-0 left-1/2 h-[540px] w-screen -translate-x-1/2" />

      <header className="mx-auto flex w-full max-w-6xl items-center justify-between px-4 py-5 sm:px-8">
        <div className="flex items-center gap-3">
          <Link
            href="/"
            className="press flex size-11 items-center justify-center rounded-full border border-[var(--line)] bg-[var(--surface)] text-[var(--ink)] hover:border-[var(--line-strong)] focus-visible:outline-2 focus-visible:outline-[var(--plum)] sm:size-10"
            aria-label="Quay về cửa hàng TechDesk"
          >
            <ArrowLeft className="size-4" aria-hidden="true" />
          </Link>
          <Logo />
        </div>
        <ThemeToggle className="size-11 sm:size-10" />
      </header>

      <main className="mx-auto flex w-full max-w-5xl flex-1 items-center px-4 pb-16 sm:px-8">
        <div className="grid w-full grid-cols-1 gap-6 lg:grid-cols-[1.1fr_1fr] lg:items-stretch">
          {/* Cột trái: Giá trị & Nút vào nhanh cho Ban Giám Khảo */}
          <section className="theme-dark edge-glow relative flex flex-col justify-between overflow-hidden rounded-3xl bg-[var(--panel)] p-6 text-[var(--ink)] sm:p-8">
            <AuroraBackdrop />
            <div className="relative">
              <div className="inline-flex items-center gap-2 whitespace-nowrap rounded-full border border-[#ff8fc8]/35 bg-[#ff2d95]/15 px-3 py-1 text-[11px] font-semibold text-[#ff9fd0] sm:text-xs">
                <Store className="size-3.5 shrink-0" aria-hidden="true" />
                Trung tâm Human-in-the-Loop
              </div>
              <h1 className="font-display mt-4 text-3xl leading-[1.08] font-extrabold tracking-[-0.025em] text-white sm:text-4xl">
                Bàn điều hành Chủ shop TechDesk
              </h1>
              <p className="mt-3 max-w-md text-[14.5px] leading-relaxed text-[#cfc9e2]">
                Nơi con người giữ quyền quyết định cuối cùng cho các ca vượt quyền AI: phê duyệt
                chiết khấu sỉ B2B, đối soát biên lai nghi gian lận, theo dõi tồn kho và X-Ray 5
                Khiên Guardrails.
              </p>

              <ul className="mt-6 space-y-2.5 text-[13.5px] leading-relaxed text-[#cfc9e2]">
                <li className="flex items-start gap-2.5">
                  <ShieldCheck className="mt-0.5 size-4 shrink-0 text-emerald-300" aria-hidden="true" />
                  <span>
                    Phiên quản trị Chủ shop tách biệt hoàn toàn với tài khoản khách hàng (từ chối mã
                    lỗi <code className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-xs text-white">403</code> nếu dùng nhầm quyền).
                  </span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Sparkles className="mt-0.5 size-4 shrink-0 text-[#ff9fd0]" aria-hidden="true" />
                  <span>
                    Hỗ trợ chế độ <strong className="text-white">Xem Đôi Khách ↔ Chủ shop</strong> để
                    thử nghiệm chốt đơn và duyệt sỉ trực tiếp trên một màn hình.
                  </span>
                </li>
              </ul>
            </div>

            {config?.demo_login_enabled !== false ? (
              <div className="relative mt-8 rounded-2xl border border-white/15 bg-white/[0.06] p-4 backdrop-blur-md">
                <p className="text-xs font-semibold text-[#ff9fd0]">
                  Dành cho Ban Giám Khảo MoMo Tech Contest
                </p>
                <p className="mt-1 text-[13px] leading-snug text-white/85">
                  Vào ngay bàn điều hành bằng phiên Chủ shop Demo (không cần nhập mật khẩu).
                </p>
                <button
                  type="button"
                  disabled={pending !== null}
                  onClick={() => void handleDemoEnter()}
                  className="press mt-3 inline-flex min-h-11 w-full items-center justify-center gap-2 whitespace-nowrap rounded-full border border-white/25 bg-white/12 px-3 text-[13px] font-semibold text-white hover:bg-white/20 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white disabled:opacity-60 sm:px-4 sm:text-sm"
                >
                  <Sparkles className="size-4 shrink-0 text-[#ff9fd0]" aria-hidden="true" />
                  {pending === "demo" ? "Đang mở bàn điều hành…" : "Mở bản Demo (1 chạm)"}
                </button>
              </div>
            ) : null}
          </section>

          {/* Cột phải: Đăng nhập Chủ shop bằng mật khẩu thật */}
          <section className="edge-glow flex flex-col justify-center rounded-3xl bg-[var(--surface)] p-6 shadow-[var(--lift-shadow)] sm:p-8">
            <div className="flex items-center gap-3">
              <span className="flex size-11 items-center justify-center rounded-2xl bg-[var(--plum-soft)] text-[var(--plum-bright)]">
                <KeyRound className="size-5" aria-hidden="true" />
              </span>
              <div>
                <h2 className="font-display text-xl font-bold tracking-tight text-[var(--ink)]">
                  Đăng nhập Chủ shop
                </h2>
                <p className="text-[13px] text-[var(--ink-dim)]">
                  Phiên quản trị riêng biệt dành cho Chủ shop
                </p>
              </div>
            </div>

            <form onSubmit={handleCredentialSubmit} noValidate className="mt-6 space-y-4">
              {error ? <FormAlert tone="error">{error}</FormAlert> : null}

              <TextField
                label="Tài khoản / SĐT Chủ shop"
                name="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                required
              />

              <PasswordField
                label="Mật khẩu quản trị"
                name="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                placeholder="Nhập mật khẩu Chủ shop"
                hint={
                  config?.demo_login_enabled ? (
                    <span className="text-[var(--ink-dim)]">
                      Mật khẩu thử nghiệm mặc định:{" "}
                      <code className="rounded bg-[var(--surface-warm)] px-1.5 py-0.5 font-mono text-xs font-semibold whitespace-nowrap text-[var(--ink)]">
                        techdesk-owner-2026
                      </code>
                    </span>
                  ) : undefined
                }
                required
              />

              <SubmitButton pending={pending === "login"} className="w-full">
                Mở bàn điều hành
              </SubmitButton>
            </form>
          </section>
        </div>
      </main>
    </div>
  );
}
