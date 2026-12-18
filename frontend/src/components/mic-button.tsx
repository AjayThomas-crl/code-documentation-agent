"use client";

import { Loader2, Mic, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { transcribe } from "@/lib/api";

const MAX_SECONDS = 60;

type Phase = "idle" | "recording" | "transcribing";

/** Records a spoken question in the browser and returns its text (transcribed on the server). */
export function MicButton({
  disabled,
  onText,
  onError,
}: {
  disabled: boolean;
  onText: (text: string) => void;
  onError: (message: string | null) => void;
}) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [seconds, setSeconds] = useState(0);
  const recorder = useRef<MediaRecorder | null>(null);

  useEffect(() => {
    if (phase !== "recording") return;
    const timer = setInterval(() => {
      setSeconds((s) => {
        if (s + 1 >= MAX_SECONDS) recorder.current?.stop();
        return s + 1;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [phase]);

  useEffect(() => () => recorder.current?.stream.getTracks().forEach((t) => t.stop()), []);

  async function start() {
    onError(null);
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      onError("This browser can't record audio.");
      return;
    }
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      onError("Microphone access was blocked. Allow it in the browser to ask by voice.");
      return;
    }
    const chunks: Blob[] = [];
    const rec = new MediaRecorder(stream);
    rec.ondataavailable = (e) => e.data.size > 0 && chunks.push(e.data);
    rec.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      recorder.current = null;
      const audio = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
      if (audio.size === 0) {
        setPhase("idle");
        return;
      }
      setPhase("transcribing");
      try {
        const text = await transcribe(audio);
        if (text) onText(text);
        else onError("No speech was heard. Try again a little closer to the microphone.");
      } catch (err) {
        onError(err instanceof Error ? err.message : "Couldn't transcribe the recording.");
      } finally {
        setPhase("idle");
      }
    };
    recorder.current = rec;
    setSeconds(0);
    rec.start();
    setPhase("recording");
  }

  if (phase === "transcribing") {
    return (
      <Button type="button" size="icon-lg" variant="ghost" disabled aria-label="Transcribing">
        <Loader2 className="animate-spin motion-reduce:animate-none" />
      </Button>
    );
  }
  if (phase === "recording") {
    return (
      <Button
        type="button"
        variant="secondary"
        onClick={() => recorder.current?.stop()}
        aria-label="Stop recording"
        className="h-9 gap-1.5 bg-highlight px-2.5 text-highlight-foreground tabular-nums hover:bg-highlight/80"
      >
        <Square className="size-3 fill-current" /> {seconds}s
      </Button>
    );
  }
  return (
    <Button
      type="button"
      size="icon-lg"
      variant="ghost"
      onClick={start}
      disabled={disabled}
      aria-label="Ask by voice"
      title="Ask by voice"
    >
      <Mic />
    </Button>
  );
}
