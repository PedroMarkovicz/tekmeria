import { useEffect, useState } from "react";
import { checkHandle, type HandleCheck } from "./handle";

const RESULTS: Record<HandleCheck, { icon: string; tone: string; title: string; text: string }> = {
  genuine: {
    icon: "\u2713",
    tone: "good",
    title: "Genuine",
    text: "The code matches this paper and this passage.",
  },
  forged: {
    icon: "\u2717",
    tone: "bad",
    title: "Forged",
    text: "It looks right, but the code does not belong to this paper and passage.",
  },
  malformed: {
    icon: "!",
    tone: "bad",
    title: "Malformed",
    text: "This is not the form of a citation, so there is nothing to look up.",
  },
};

/** Lets a visitor edit a genuine handle and see the check fail. */
export function TryHandle({ genuine }: { genuine: string }) {
  const [text, setText] = useState(genuine);
  const [result, setResult] = useState<HandleCheck>("genuine");
  useEffect(() => {
    let current = true; // a slower, older check must not overwrite a newer one
    void checkHandle(text.trim()).then((next) => {
      if (current) setResult(next);
    });
    return () => {
      current = false;
    };
  }, [text]);
  const { icon, tone, title, text: explanation } = RESULTS[result];
  const lastDigit = /\d(?=\/)/;

  return (
    <div className="try">
      <label htmlFor="try-handle">Edit this citation</label>
      <input
        id="try-handle"
        className={`handle-bar tint-${tone}`}
        value={text}
        onChange={(event) => setText(event.target.value)}
        spellCheck={false}
        autoComplete="off"
        autoCapitalize="none"
        aria-describedby="try-result"
      />
      <p id="try-result" className="try-result" role="status">
        <strong className={`tone-${tone}`}>
          <span aria-hidden="true">{icon}</span> {title}.
        </strong>{" "}
        {explanation}
      </p>
      <div className="try-actions">
        <button
          type="button"
          className="quiet"
          onClick={() => setText(genuine.replace(lastDigit, (d) => String((Number(d) + 1) % 10)))}
        >
          Point it at another paper
        </button>
        <button type="button" className="quiet" onClick={() => setText(genuine)}>
          Restore the original
        </button>
      </div>
    </div>
  );
}
