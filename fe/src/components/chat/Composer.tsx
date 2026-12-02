"use client";

import type { ClipboardEvent, DragEvent, FormEvent, KeyboardEvent } from "react";
import { useEffect, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  ImagePlus,
  Loader2,
  Paperclip,
  SendHorizontal,
  Square,
  X,
} from "lucide-react";

import { Button } from "@/components/ui/button";

const QUICK_CHIPS = [
  {
    label: "Tư vấn phím Mac",
    prompt: "Mình dùng MacBook, cần bàn phím cơ không dây dưới 2 triệu",
  },
  {
    label: "Hết hàng → thay thế",
    prompt: "Củ sạc GaN CHG-002 còn hàng không? Nếu hết gợi ý mẫu thay thế tương đương còn kho",
  },
  {
    label: "Báo giá + Trả góp 0%",
    prompt: "Báo giá 2 hub USB-C HUB-001 và 1 sạc GaN CHG-001, trả góp 6 tháng",
  },
  {
    label: "Đơn sỉ B2B (12 bộ)",
    prompt: "Báo giá sỉ 12 bàn phím KB-001 và 12 chuột MS-002 kèm xuất hóa đơn VAT cho văn phòng",
  },
  {
    label: "Kiểm tra bảo hành",
    prompt: "Kiểm tra đơn DH-0001 số 0901000111, bàn phím mất kết nối Bluetooth",
  },
];

const VISION_SAMPLE_CHIPS = [
  {
    label: "Ảnh rối dây",
    sampleRef: "sample:desk_messy_cables.png",
    prompt:
      "Mình gửi ảnh góc bàn hiện tại đang bị rối dây và thiếu cổng kết nối, nhờ shop bắt bệnh và gợi ý combo Hub USB-C, sạc GaN & khay đi dây đồng bộ ạ.",
  },
  {
    label: "Ảnh góc bàn",
    sampleRef: "sample:desk_setup_sample.png",
    prompt: "Mình gửi ảnh góc làm việc hiện tại, nhờ shop tư vấn thêm phụ kiện công thái học phù hợp ạ.",
  },
  {
    label: "Ảnh sỉ B2B",
    sampleRef: "sample:b2b_shopping_list.png",
    prompt: "Nhờ shop đọc danh sách thiết bị trong ảnh này và tính báo giá sỉ B2B giúp mình.",
  },
  {
    label: "Ảnh bill trùng mã",
    sampleRef: "sample:bill_duplicate_txref.png",
    prompt:
      "Mình đã chuyển khoản đơn DH-0005 (SĐT 0905000555), nhờ shop kiểm tra ảnh biên lai này giúp mình.",
  },
];

export interface PendingImageAttachment {
  previewUrl: string;
  name: string;
  sizeBytes?: number;
  imageRef: string | null;
  uploading: boolean;
  error: string | null;
}

interface ComposerProps {
  /** Dạng thu gọn cho khung chat nổi: bỏ dòng gợi ý phím tắt, placeholder ngắn. */
  compact?: boolean;
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onStop?: () => void;
  onQuickSend?: (prompt: string) => void;
  showQuickChips?: boolean;
  disabled: boolean;
  attachment: PendingImageAttachment | null;
  onAttachFile: (file: File) => void;
  onRemoveAttachment: () => void;
  onSelectSample: (sampleRef: string, label: string, prompt: string) => void;
}

export function Composer({
  compact = false,
  value,
  onChange,
  onSubmit,
  onStop,
  onQuickSend,
  showQuickChips = false,
  disabled,
  attachment,
  onAttachFile,
  onRemoveAttachment,
  onSelectSample,
}: ComposerProps) {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const chipScrollRef = useRef<HTMLDivElement | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [scrollEdges, setScrollEdges] = useState({ left: false, right: false });

  function updateChipScrollEdges(el: HTMLDivElement | null) {
    if (!el) return;
    const left = el.scrollLeft > 4;
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 4;
    setScrollEdges((prev) => (prev.left === left && prev.right === right ? prev : { left, right }));
  }

  useEffect(() => {
    const el = chipScrollRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => updateChipScrollEdges(el));
    ro.observe(el);
    const raf = window.requestAnimationFrame(() => updateChipScrollEdges(el));
    return () => {
      ro.disconnect();
      window.cancelAnimationFrame(raf);
    };
  }, [showQuickChips]);

  const canSend =
    !disabled &&
    !attachment?.uploading &&
    !attachment?.error &&
    (Boolean(value.trim()) || Boolean(attachment?.imageRef));

  function syncHeight(el: HTMLTextAreaElement) {
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 144)}px`;
  }

  function submitCurrent() {
    if (!canSend) {
      return;
    }
    onSubmit();
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
  }

  function handleFormSubmit(e: FormEvent) {
    e.preventDefault();
    submitCurrent();
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submitCurrent();
    }
  }

  function handlePaste(e: ClipboardEvent<HTMLTextAreaElement>) {
    if (disabled) {
      return;
    }
    const items = e.clipboardData?.items;
    if (!items) {
      return;
    }
    for (const item of items) {
      if (item.kind === "file" && item.type.startsWith("image/")) {
        const pasted = item.getAsFile();
        if (pasted) {
          e.preventDefault();
          onAttachFile(pasted);
          break;
        }
      }
    }
  }

  function handleDragOver(e: DragEvent<HTMLFormElement>) {
    if (Array.from(e.dataTransfer?.types ?? []).includes("Files")) {
      e.preventDefault();
      if (!disabled) {
        setIsDragging(true);
      }
    }
  }

  function handleDragLeave(e: DragEvent<HTMLFormElement>) {
    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
      setIsDragging(false);
    }
  }

  function handleDrop(e: DragEvent<HTMLFormElement>) {
    e.preventDefault();
    setIsDragging(false);
    if (disabled) {
      return;
    }
    const file = e.dataTransfer?.files?.[0];
    if (file) {
      onAttachFile(file);
    }
  }

  return (
    <div
      className={`w-full border-t border-[var(--line-strong)]/90 bg-[var(--surface)]/85 backdrop-blur-md ${
        compact ? "px-3 py-2.5" : "px-3 py-3 sm:px-6"
      }`}
    >
      <div className="mx-auto flex w-full max-w-3xl min-w-0 flex-col gap-2">
        <div className="flex w-full min-w-0 items-center gap-1.5">
          {scrollEdges.left ? (
            <button
              type="button"
              aria-label="Cuộn sang trái"
              onClick={() => chipScrollRef.current?.scrollBy({ left: -220, behavior: "smooth" })}
              className="press flex size-7 shrink-0 items-center justify-center rounded-full border border-[var(--line-strong)] bg-[var(--surface)] text-[var(--ink)] shadow-xs hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
            >
              <ChevronLeft className="size-3.5" aria-hidden="true" />
            </button>
          ) : null}

          <div
            ref={chipScrollRef}
            onScroll={(e) => updateChipScrollEdges(e.currentTarget)}
            onWheel={(e) => {
              const el = e.currentTarget;
              if (el.scrollWidth > el.clientWidth && Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
                el.scrollBy({ left: e.deltaY, behavior: "auto" });
              }
            }}
            className={`flex min-w-0 flex-1 items-center gap-1.5 overflow-x-auto pb-0.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden ${
              scrollEdges.left && scrollEdges.right
                ? "[mask-image:linear-gradient(to_right,transparent,black_20px,black_calc(100%-24px),transparent)]"
                : scrollEdges.left
                  ? "[mask-image:linear-gradient(to_right,transparent,black_20px)]"
                  : scrollEdges.right
                    ? "[mask-image:linear-gradient(to_right,black_calc(100%-32px),transparent)]"
                    : ""
            }`}
          >
            {showQuickChips
              ? QUICK_CHIPS.map((chip) => (
                  <button
                    key={chip.label}
                    type="button"
                    disabled={disabled}
                    onClick={() => (onQuickSend ? onQuickSend(chip.prompt) : onChange(chip.prompt))}
                    className="shrink-0 rounded-full border border-[var(--line-strong)] bg-[var(--surface-warm)] px-3 py-1 text-xs font-medium text-[var(--ink-dim)] transition-colors hover:border-[var(--plum)]/45 hover:bg-[var(--plum-soft)] hover:text-[var(--plum)] disabled:opacity-50"
                  >
                    {chip.label}
                  </button>
                ))
              : null}

            <span className="inline-flex shrink-0 items-center gap-1 pl-0.5 text-[11px] font-medium text-[var(--ink-dim)]">
              <Paperclip className="size-3 text-[var(--plum)]" />
              <span>Thử ảnh mẫu:</span>
            </span>
            {VISION_SAMPLE_CHIPS.map((sample) => (
              <button
                key={sample.sampleRef}
                type="button"
                disabled={disabled}
                onClick={() => onSelectSample(sample.sampleRef, sample.label, sample.prompt)}
                className="shrink-0 rounded-full border border-[var(--plum-border)] bg-[var(--plum-soft)]/80 px-2.5 py-1 text-xs font-medium text-[var(--plum)] transition-colors hover:border-[var(--plum)] hover:bg-[var(--plum-soft)] disabled:opacity-50"
              >
                {sample.label}
              </button>
            ))}
          </div>

          {scrollEdges.right ? (
            <button
              type="button"
              aria-label="Xem thêm gợi ý"
              onClick={() => chipScrollRef.current?.scrollBy({ left: 220, behavior: "smooth" })}
              className="press flex size-7 shrink-0 items-center justify-center rounded-full border border-[var(--line-strong)] bg-[var(--surface)] text-[var(--ink)] shadow-xs hover:border-[var(--plum)] hover:text-[var(--plum)] focus-visible:outline-2 focus-visible:outline-[var(--plum)]"
            >
              <ChevronRight className="size-3.5" aria-hidden="true" />
            </button>
          ) : null}
        </div>

        <form
          onSubmit={handleFormSubmit}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
          className={`flex w-full min-w-0 flex-col gap-2 rounded-2xl border bg-[var(--surface)] px-3 py-2 shadow-xs transition ${
            isDragging
              ? "border-[var(--plum)] bg-[var(--plum-soft)]/40 ring-3 ring-[var(--plum)]/15"
              : "border-[var(--line-strong)] focus-within:border-[var(--plum)]/70 focus-within:ring-3 focus-within:ring-[var(--plum)]/12"
          }`}
        >
          {attachment ? (
            <div className="flex items-center justify-between gap-2 rounded-xl border border-[var(--line-strong)] bg-[var(--surface-warm)] px-2.5 py-1.5">
              <div className="flex min-w-0 items-center gap-2.5">
                {attachment.previewUrl ? (
                  /* eslint-disable-next-line @next/next/no-img-element */
                  <img
                    src={attachment.previewUrl}
                    alt={attachment.name}
                    className="size-11 shrink-0 rounded-lg border border-[var(--line-strong)] bg-[var(--surface)] object-cover"
                  />
                ) : null}
                <div className="min-w-0">
                  <div className="truncate text-xs font-medium text-[var(--ink)]">
                    {attachment.name}
                  </div>
                  {attachment.uploading ? (
                    <div className="flex items-center gap-1 text-[11px] text-[var(--plum)]">
                      <Loader2 className="size-3 animate-spin" />
                      <span>Đang tải ảnh lên...</span>
                    </div>
                  ) : attachment.error ? (
                    <div className="text-[11px] font-medium text-rose-600">{attachment.error}</div>
                  ) : (
                    <div className="text-[11px] text-[var(--ink-dim)]">
                      Sẵn sàng phân tích ảnh
                      {attachment.sizeBytes
                        ? ` · ${(attachment.sizeBytes / 1024).toFixed(0)} KB`
                        : ""}
                    </div>
                  )}
                </div>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="xs"
                onClick={onRemoveAttachment}
                aria-label="Xóa ảnh đính kèm"
                className="size-7 shrink-0 p-0 text-[var(--ink-dim)] hover:text-[var(--ink)]"
              >
                <X className="size-3.5" />
              </Button>
            </div>
          ) : null}

          <div className="flex w-full min-w-0 items-end gap-2">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) {
                  onAttachFile(file);
                }
              }}
            />

            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={disabled}
              onClick={() => fileInputRef.current?.click()}
              title="Đính kèm ảnh sản phẩm, danh sách mua sỉ hoặc biên lai CK (PNG/JPEG/WebP <= 5MB)"
              aria-label="Đính kèm ảnh"
              className="h-9 shrink-0 rounded-xl px-2.5 text-[var(--ink-dim)] hover:bg-[var(--plum-soft)] hover:text-[var(--plum)]"
            >
              <ImagePlus className="size-4" />
            </Button>

            <textarea
              ref={textareaRef}
              rows={1}
              maxLength={4000}
              value={value}
              onChange={(e) => {
                onChange(e.target.value);
                syncHeight(e.target);
              }}
              onKeyDown={handleKeyDown}
              onPaste={handlePaste}
              placeholder={
                isDragging
                  ? "Thả ảnh vào đây..."
                  : compact
                    ? "Nhắn cho trợ lý…"
                    : "Nhắn nhu cầu hoặc gửi ảnh..."
              }
              disabled={disabled}
              className={`max-h-36 min-h-[36px] min-w-0 flex-1 resize-none ${
                value ? "overflow-y-auto" : "overflow-y-hidden"
              } bg-transparent [scrollbar-width:thin] py-2 text-[14.5px] leading-5 text-[var(--ink)] placeholder:text-[var(--ink-faint)] focus:outline-none disabled:opacity-60`}
            />

            {disabled && onStop ? (
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={onStop}
                className="h-9 shrink-0 gap-1.5 rounded-xl border-[var(--line-strong)] bg-[var(--surface)] px-3 text-[var(--ink-dim)] hover:border-rose-300 hover:bg-rose-50 hover:text-rose-700"
                aria-label="Dừng phản hồi"
              >
                <Square className="size-3.5 fill-current" />
                <span className="hidden sm:inline">Dừng</span>
              </Button>
            ) : (
              <Button
                type="submit"
                size="sm"
                disabled={!canSend}
                aria-label="Gửi tin nhắn"
                className="h-11 min-w-11 shrink-0 gap-1.5 rounded-xl bg-[var(--plum)] px-3.5 text-white hover:bg-[var(--plum-hover)] sm:h-9"
              >
                <SendHorizontal className="size-4" />
                <span className="hidden sm:inline">Gửi</span>
              </Button>
            )}
          </div>
        </form>

        <div
          className={`hidden items-center justify-between px-1 text-[11px] text-[var(--ink-faint)] ${
            compact ? "" : "sm:flex"
          }`}
        >
          <span>Enter để gửi · Kéo thả hoặc dán ảnh trực tiếp (PNG/JPEG/WebP tối đa 5MB)</span>
          <span>Giá VND &amp; tồn kho xác thực trực tiếp từ máy chủ</span>
        </div>
      </div>
    </div>
  );
}
