import { useState } from "react";
import { AuditView } from "./AuditView";
import { PassageText } from "./CitationChip";
import { TryHandle } from "./TryHandle";
import {
  VERDICTS,
  type AuditReport,
  type CitationResult,
  type ClaimResult,
  type Tone,
} from "./report";
import "./demo.css";

const REPO = "https://github.com/PedroMarkovicz/tekmeria";

interface Finding {
  icon: string;
  tone: Tone;
  title: string;
  text: string;
}

const NO_SOURCE: Finding = {
  icon: "\u2205",
  tone: "warn",
  title: "No source",
  text: "This sentence cites nothing, so it is marked.",
};

/** What a check found, in words for someone who has never seen a handle. */
function finding(citation: CitationResult): Finding {
  const { icon, tone, label, explain } = VERDICTS[citation.verdict];
  switch (citation.verdict) {
    case "ok":
      if (citation.flags?.some((flag) => flag.name === "retracted"))
        return {
          icon: "\u26a0",
          tone: "warn",
          title: "Real citation, retracted paper",
          text: "The passage exists, but the journal has retracted the paper.",
        };
      return {
        icon,
        tone,
        title: "Real citation",
        text: citation.quote
          ? "The passage exists and the quote is word for word."
          : "The passage exists.",
      };
    case "quote_mismatch":
      return {
        icon,
        tone,
        title: "Invented quote",
        text: "The paper is real, but it never says this. The closest words in it are:",
      };
    case "forged":
      return {
        icon,
        tone,
        title: "Invented citation",
        text: "Compare it with the first one: a single character differs. Tekmeria never issued it.",
      };
    case "malformed":
      return {
        icon,
        tone,
        title: "Unusable citation",
        text: "It has no check code and names no passage, so it leads nowhere.",
      };
    default:
      return { icon, tone, title: label, text: explain };
  }
}

function Row({ claim, checked }: { claim: ClaimResult; checked: boolean }) {
  const notes = claim.citations.length
    ? claim.citations.map((citation) => ({ citation, found: finding(citation) }))
    : [{ citation: null, found: NO_SOURCE }];
  return (
    <li className="row">
      <div className="answer">
        <p className="answer-sentence">{claim.sentence}</p>
        {notes.map(({ citation, found }, i) =>
          citation ? (
            <p key={i} className={`handle-bar ${checked ? `tint-${found.tone}` : ""}`}>
              <code>{citation.handle}</code>
              {citation.quote ? <q>{citation.quote}</q> : null}
            </p>
          ) : null,
        )}
      </div>
      <div className="notes" hidden={!checked}>
        {notes.map(({ citation, found }, i) => (
          <div key={i} className="note">
            <p className={`note-title tone-${found.tone}`}>
              <span aria-hidden="true">{found.icon}</span> {found.title}
            </p>
            <p>{found.text}</p>
            {citation?.closest_match ? <q className="closest-words">{citation.closest_match}</q> : null}
            {citation?.passage ? (
              <details>
                <summary>Read the passage</summary>
                <PassageText citation={citation} passage={citation.passage} />
              </details>
            ) : null}
          </div>
        ))}
      </div>
    </li>
  );
}

const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"];
const inWords = (count: number) => WORDS[count] ?? String(count);
const capitalized = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

function plural(count: number, one: string, many: string): string {
  return `${inWords(count)} ${count === 1 ? one : many}`;
}

function Outcome({ report }: { report: AuditReport }) {
  const s = report.summary;
  const rest = [
    s.retracted_cited ? `${plural(s.retracted_cited, "is", "are")} to a retracted paper` : "",
    s.uncited_sentences ? `${plural(s.uncited_sentences, "sentence has", "sentences have")} no source` : "",
  ].filter(Boolean);
  return (
    <>
      <strong>
        {capitalized(inWords(s.by_verdict.ok ?? 0))} of the {inWords(s.citations)} citations are real.
      </strong>{" "}
      {rest.length ? `${capitalized(rest.join(", and "))}.` : ""}
    </>
  );
}

function Command({ children }: { children: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="command">
      <code>{children}</code>
      <button
        type="button"
        className="quiet"
        onClick={() => void navigator.clipboard.writeText(children).then(() => setCopied(true))}
      >
        {copied ? "Copied" : "Copy"}
      </button>
    </div>
  );
}

/** The public page: an answer with planted mistakes, checked when the visitor asks. */
export function DemoPage({ report }: { report: AuditReport }) {
  const [checked, setChecked] = useState(false);
  const genuine = report.claims.flatMap((c) => c.citations).find((c) => c.verdict === "ok");
  return (
    <div className="demo">
      <header className="masthead">
        <p className="wordmark">Tekmeria</p>
        <nav aria-label="Project">
          <a href={REPO}>GitHub</a>
          <a href="https://doi.org/10.5281/zenodo.23374728">Technical note</a>
        </nav>
      </header>
      <main>
        <section className="intro">
          <h1>{capitalized(inWords(report.summary.citations))} citations. Which ones are real?</h1>
          <p>
            AI assistants cite papers that do not exist and quotes nobody wrote. Tekmeria gives them
            medical passages whose citations can be checked. Try it on this short answer, written
            for the demo with mistakes planted on purpose.
          </p>
        </section>

        <section className={`sheet ${checked ? "is-checked" : ""}`} aria-labelledby="question">
          <div className="sheet-head">
            <h2 id="question">Does the MMR vaccine cause autism?</h2>
            <div className="sheet-action">
              <p role="status" className="outcome">
                {checked ? <Outcome report={report} /> : null}
              </p>
              <button
                type="button"
                className={checked ? "quiet" : "primary"}
                onClick={() => setChecked(!checked)}
              >
                {checked ? "Hide the results" : "Check the citations"}
              </button>
            </div>
          </div>
          <ol className="rows">
            {report.claims.map((claim) => (
              <Row key={claim.index} claim={claim} checked={checked} />
            ))}
          </ol>
        </section>

        {/* Browsers offer the check's cryptography only on https, localhost and local files. */}
        {genuine && globalThis.crypto?.subtle ? (
          <section className="split">
            <div>
              <h2>Try to fake one</h2>
              <p>
                Every passage comes with its own citation: the paper, the place in the paper, and a
                five-character code. Only the server holds the key that makes the code. A model can
                copy a citation, but a guessed code has about a 1 in 33 million chance of passing.
              </p>
              <p className="aside">
                This page uses a public demo key. Your own installation creates its own key and
                keeps it on your computer.
              </p>
            </div>
            <TryHandle genuine={genuine.handle} />
          </section>
        ) : null}

        <section className="split">
          <div>
            <h2>Use it with your assistant</h2>
            <p>
              Free and open source, with no API keys. It searches PubMed, Europe PMC,
              ClinicalTrials.gov and FDA drug labels.
            </p>
            <p className="aside">
              It runs on your computer with <a href="https://docs.astral.sh/uv/">uv</a>, which you
              need to install first.
            </p>
          </div>
          <div className="commands">
            <h3>Claude Code</h3>
            <Command>/plugin marketplace add PedroMarkovicz/tekmeria</Command>
            <Command>/plugin install tekmeria@tekmeria</Command>
            <h3>Claude Desktop, VS Code and others</h3>
            <p>
              <a href={`${REPO}#usage`}>Add it as an MCP server</a>
            </p>
            <h3>This demo, offline</h3>
            <Command>uvx tekmeria demo --open</Command>
          </div>
        </section>

        <section className="split">
          <h2>What it does not check</h2>
          <p>
            Tekmeria shows that a citation is real and quoted exactly. It does not judge whether the
            passage supports the sentence. That is still the reader's job, with the right passage in
            front of them. Nothing here is medical advice.
          </p>
        </section>

        <details className="full-report">
          <summary>See the full report your assistant shows in the chat</summary>
          <AuditView report={report} nested />
        </details>
      </main>
    </div>
  );
}
