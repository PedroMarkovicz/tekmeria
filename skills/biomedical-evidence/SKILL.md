---
name: biomedical-evidence
description: Answers medical, drug and clinical-trial questions from PubMed, Europe PMC, ClinicalTrials.gov and FDA labels, with citations that are checked before the user sees them. Use it whenever someone asks what the evidence says about a treatment, vaccine, drug, dose, side effect, diagnosis or disease, wants a claim backed by papers or trials, or asks for sources, PMIDs or a short literature summary, even if they do not mention tekmeria. Not for checking the reference list of a manuscript that already exists.
---

# Biomedical evidence with checked citations

Every passage the tekmeria tools return carries a handle: a citation that only this server can issue. `audit_answer` later proves which handles are genuine and which quotes are word for word. It cannot tell whether a passage supports the sentence that cites it. That judgement is yours, and it is step 4.

If the tekmeria tools are missing, say so and point to https://github.com/PedroMarkovicz/tekmeria#usage. Do not answer from memory with citations: those are the ones that turn out to be invented.

## 1. Search

Turn the question into its parts (who, which intervention, compared with what, which outcome) and pick the source that would hold the answer:

| The question is about | Start with |
| --- | --- |
| Whether something works, causes harm, or is associated | `search_literature` with `study_designs: ["meta_analysis", "systematic_review"]`, then `["randomized_controlled_trial"]` |
| What is being tested, or a trial's registered outcomes and results | `search_trials` |
| Approved uses, doses, warnings, contraindications | `search_drug_labels` |

Use short keyword queries, not the user's whole sentence. If the first page is off target, change the words before asking for more pages. Recent papers often have no study design recorded yet, so also search once without that filter when recency matters. Set `exclude_retracted: true`, unless the question is about the retracted work itself.

Label searches list the newest label first, which is often a repackager's. Prefer the label of the company that makes the drug, and check that the active ingredient is the one asked about.

## 2. Fetch

Call `fetch_passages` on the 3 to 8 records that best fit the question. A title is not enough to support a finding. Ask for `sections: ["abstract"]` first. For an open-access article whose abstract lacks the detail you need, fetch its `pmcid:` record with `full_text: true`.

Labels and trials are long, so ask for the sections you need: `["boxed_warning", "contraindications"]` for a label, `["summary", "outcome.primary", "results"]` for a trial. When a trial hit lists the papers that report it (`results in:`), fetch those too: they are easier to read and to quote.

If `source_status` shows a source as degraded or unavailable, say so in the answer. A failed search is not the same as finding nothing.

Look for evidence that disagrees as well as evidence that agrees. An answer that hides a conflict is worse than one with fewer citations.

## 3. Draft

Write the answer in plain sentences, one finding per sentence, and put its handle in square brackets before the full stop. Copy handles character by character from the tool results.

- For a number, dose or outcome, add the exact words: the handle, a space, then the quote in double quotes, all inside the brackets. Keep quotes short, and copy them without fixing anything.
- Say what kind of study it is and in whom. "In a trial of 17,604 adults with heart disease" tells the reader more than "studies show".
- If nothing you fetched supports a sentence, delete it or say that you found no evidence.

## 4. Check support, then audit

Reread each cited passage beside its sentence and ask whether a careful reader who saw only that passage would agree. Fix the sentence, not the passage. The usual faults:

- the sentence is broader than the study (other patients, other dose, "prevents" for "was associated with");
- the direction or the comparison group is swapped;
- a background sentence in the paper is cited as if it were its finding;
- the number is right but belongs to another group or outcome.

Then send every sentence of the draft to `audit_answer` as `answer_text`, without its headings (each heading would count as an uncited sentence), and act on each result:

| Result | What to do |
| --- | --- |
| `forged` or `malformed` | You changed or invented a handle. Copy the right one from the tool results, or remove the claim. |
| `quote_mismatch` | Replace the quote with the passage's own words, and check that the sentence still holds. |
| `withdrawn` | The source is gone. Find another or remove the claim. |
| `unavailable` | The source could not be reached. Try once more, then tell the user. |
| `ok` with `retracted` | Do not use it as evidence. Mention it only if the retraction matters to the question, and say it was retracted. |
| `ok` with `preprint` | Keep it only if you tell the reader it is not peer reviewed. |
| A sentence marked uncited | Cite it, remove it, or leave it if it makes no factual claim. |

Audit again after any change, until every remaining citation is `ok`. If two rounds do not get there, remove what still fails.

## 5. Answer

Handles are for checking, not for reading. In the final answer, replace each one with a number and change nothing else in the audited sentences:

```markdown
**Short answer.** One or two sentences, with how sure the evidence allows you to be.

The findings, each with its number [1].

**What this leaves open.** Conflicts, missing evidence, who was not studied.

**Sources**
1. Title. Journal, year. Study type. Link. `the full handle`

Citations checked with tekmeria: 5 of 5 genuine, 3 of 3 quotes word for word.
Whether each source supports its sentence was my own reading, not an automatic check.
```

Take the counts in the last lines from the final audit. Link articles as `https://pubmed.ncbi.nlm.nih.gov/<PMID>/` and trials as `https://clinicaltrials.gov/study/<NCT number>`. Keep the handle in the source list so the user can have it checked again.

Match the length to the question: a yes-or-no question deserves a short paragraph, not a review. For a question about the user's own health, give the evidence and say what a clinician would need to know to apply it. Do not tell them what to take.
