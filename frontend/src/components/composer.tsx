"use client";

import { ArrowUp, Square } from "lucide-react";
import { type FormEvent, type KeyboardEvent, useState } from "react";

import { MicButton } from "@/components/mic-button";
import { Button } from "@/components/ui/button";

type Props = {
  placeholder: string;
  busy: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
};

export function Composer({ placeholder, busy, onSend, onStop }: Props) {
  const [text, setText] = useState("");
  const [voiceError, setVoiceError] = useState<string | null>(null);

  function submit(e?: FormEvent) {
    e?.preventDefault();
    const value = text.trim();
    if (!value || busy) return;
    onSend(value);
    setText("");
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    // Enter sends; Shift+Enter adds a line. Ignore Enter while an IME is composing.
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  }

  return (
    <div className="space-y-1">
    <form
      onSubmit={submit}
      className="flex items-end gap-2 rounded-2xl border border-input bg-card p-2 shadow-[0_1px_0_0_var(--border)] focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/25"
    >
      <label htmlFor="question" className="sr-only">
        Your question
      </label>
      <textarea
        id="question"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder={placeholder}
        rows={1}
        maxLength={4000}
        className="max-h-48 min-h-10 flex-1 resize-none bg-transparent px-2 py-2 outline-none [field-sizing:content] placeholder:text-muted-foreground/70"
      />
      <MicButton
        disabled={busy}
        onError={setVoiceError}
        // Spoken text goes into the box so it can be checked or edited before sending.
        onText={(spoken) => setText((t) => (t.trim() ? `${t.trimEnd()} ${spoken}` : spoken))}
      />
      {busy ? (
        <Button type="button" onClick={onStop} size="icon-lg" variant="secondary" aria-label="Stop answering">
          <Square className="fill-current" />
        </Button>
      ) : (
        <Button type="submit" size="icon-lg" disabled={!text.trim()} aria-label="Send question">
          <ArrowUp />
        </Button>
      )}
    </form>
    {voiceError && (
      <p role="alert" className="px-1 text-sm text-destructive">
        {voiceError}
      </p>
    )}
    </div>
  );
}
