"use client";

import type { ClipboardEvent, DragEvent, FormEvent, KeyboardEvent } from "react";
import { useRef, useState } from "react";
import { ImagePlus, Loader2, Paperclip, SendHorizontal, Square, X } from "lucide-react";

import { Button } from "@/components/ui/button";

const QUICK_CHIPS = [
  {
    label: "Tư vấn phím Mac",
    prompt: "Mình dùng MacBook, cần bàn phím cơ không dây dưới 2 triệu",
  },
  {
    label: "Báo giá + Trả góp 0%",
    prompt: "Báo giá 2 hub USB-C HUB-001 và 1 sạc GaN CHG-001, trả góp 6 tháng",
  },
  {
    label: "Đơn sỉ B2B (12 bộ)",
    prompt: "Báo giá sỉ 12 bàn phím KB-001 và 12 chuột MS-002 cho văn phòng",
  },
  {
    label: "Kiểm tra bảo hành",
    prompt: "Kiểm tra đơn DH-0001 số 0901000111, bàn phím mất kết nối Bluetooth",
  },
];

const VISION_SAMPLE_CHIPS = [
  {
    label: "Ảnh sỉ B2B",
    sampleRef: "sample:b2b_shopping_list.png",
    prompt: "Nhờ shop đọc danh sách thiết bị trong ảnh này và tính báo giá sỉ B2B giúp mình.",
  },
  {
    label: "Ảnh bill DH-0005",
    sampleRef: "sample:bill_valid_DH0005.png",
    prompt: "Mình đã chuyển khoản đơn DH-0005, nhờ shop kiểm tra ảnh biên lai này giúp mình.",
  },
  {
    label: "Ảnh góc bàn",
    sampleRef: "sample:desk_setup_sample.png",
    prompt: "Mình gửi ảnh góc làm việc hiện tại, nhờ shop tư vấn thêm phụ kiện phù hợp ạ.",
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
  const [isDragging, setIsDragging] = useState(false);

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
    if (disabled) {
      return;
    }
    if (Array.from(e.dataTransfer?.types ?? []).includes("Files")) {
      e.preventDefault();
      setIsDragging(true);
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
    <div className="w-full border-t border-[#E4E7EC]/90 bg-white/85 px-3 py-3 backdrop-blur-md sm:px-6">
      <div className="mx-auto flex w-full max-w-3xl min-w-0 flex-col gap-2">
        <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          {showQuickChips
            ? QUICK_CHIPS.map((chip) => (
                <button
                  key={chip.label}
                  type="button"
                  disabled={disabled}
                  onClick={() => (onQuickSend ? onQuickSend(chip.prompt) : onChange(chip.prompt))}
                  className="shrink-0 rounded-full border border-[#E4E7EC] bg-[#F8FAFC] px-3 py-1 text-xs font-medium text-[#475467] transition-colors hover:border-[#A50064]/45 hover:bg-[#FDF2F8] hover:text-[#A50064] disabled:opacity-50"
                >
                  {chip.label}
                </button>
              ))
            : null}

          <span className="inline-flex shrink-0 items-center gap-1 pl-0.5 text-[11px] font-medium text-[#667085]">
            <Paperclip className="size-3 text-[#A50064]" />
            <span>Thử ảnh mẫu:</span>
          </span>
          {VISION_SAMPLE_CHIPS.map((sample) => (
            <button
              key={sample.sampleRef}
              type="button"
              disabled={disabled}
              onClick={() => onSelectSample(sample.sampleRef, sample.label, sample.prompt)}
              className="shrink-0 rounded-full border border-[#FBCFE8] bg-[#FDF2F8]/80 px-2.5 py-1 text-xs font-medium text-[#A50064] transition-colors hover:border-[#A50064] hover:bg-[#FDF2F8] disabled:opacity-50"
            >
              {sample.label}
            </button>
          ))}
        </div>

        <form
          onSubmit={handleFormSubmit}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
          className={`flex w-full min-w-0 flex-col gap-2 rounded-2xl border bg-white px-3 py-2 shadow-xs transition ${
            isDragging
              ? "border-[#A50064] bg-[#FDF2F8]/40 ring-3 ring-[#A50064]/15"
              : "border-[#D0D5DD] focus-within:border-[#A50064]/70 focus-within:ring-3 focus-within:ring-[#A50064]/12"
          }`}
        >
          {attachment ? (
            <div className="flex items-center justify-between gap-2 rounded-xl border border-[#EAECF0] bg-[#F8FAFC] px-2.5 py-1.5">
              <div className="flex min-w-0 items-center gap-2.5">
                {attachment.previewUrl ? (
                  /* eslint-disable-next-line @next/next/no-img-element */
                  <img
                    src={attachment.previewUrl}
                    alt={attachment.name}
                    className="size-11 shrink-0 rounded-lg border border-[#E4E7EC] bg-white object-cover"
                  />
                ) : null}
                <div className="min-w-0">
                  <div className="truncate text-xs font-medium text-[#101828]">
                    {attachment.name}
                  </div>
                  {attachment.uploading ? (
                    <div className="flex items-center gap-1 text-[11px] text-[#A50064]">
                      <Loader2 className="size-3 animate-spin" />
                      <span>Đang tải ảnh lên...</span>
                    </div>
                  ) : attachment.error ? (
                    <div className="text-[11px] font-medium text-rose-600">{attachment.error}</div>
                  ) : (
                    <div className="text-[11px] text-[#667085]">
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
                className="size-7 shrink-0 p-0 text-[#667085] hover:text-[#101828]"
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
              className="h-9 shrink-0 rounded-xl px-2.5 text-[#475467] hover:bg-[#FDF2F8] hover:text-[#A50064]"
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
                  ? "Thả ảnh vào đây để đính kèm (PNG/JPEG/WebP <= 5MB)..."
                  : "Nhắn nhu cầu, dán/kéo ảnh thiết bị, danh sách sỉ B2B hoặc biên lai CK..."
              }
              disabled={disabled}
              className="max-h-36 min-h-[24px] min-w-0 flex-1 resize-none bg-transparent py-1 text-[14.5px] leading-relaxed text-[#101828] placeholder:text-[#98A2B3] focus:outline-none disabled:opacity-60"
            />

            {disabled && onStop ? (
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={onStop}
                className="h-9 shrink-0 gap-1.5 rounded-xl border-[#D0D5DD] bg-white px-3 text-[#344054] hover:border-rose-300 hover:bg-rose-50 hover:text-rose-700"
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
                className="h-9 shrink-0 gap-1.5 rounded-xl bg-[#A50064] px-3.5 text-white hover:bg-[#880052]"
              >
                <SendHorizontal className="size-4" />
                <span className="hidden sm:inline">Gửi</span>
              </Button>
            )}
          </div>
        </form>

        <div className="hidden items-center justify-between px-1 text-[11px] text-[#98A2B3] sm:flex">
          <span>Enter để gửi · Kéo thả hoặc dán ảnh trực tiếp (PNG/JPEG/WebP tối đa 5MB)</span>
          <span>Giá VND &amp; tồn kho xác thực trực tiếp từ máy chủ</span>
        </div>
      </div>
    </div>
  );
}
