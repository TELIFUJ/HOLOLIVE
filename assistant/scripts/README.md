# Official catalogue snapshots

Install the pinned dependencies in `requirements.txt`. From this repository root:

```sh
python3 scripts/collect_catalogue.py --output dist/data/characters.json --snapshots /absolute/path/to/a-new-batch-directory
```

Use a new snapshot directory for each new observation. Reusing a directory resumes its cached batch; it does not refresh its successful requests. The collector discovers the official result count and pages, parses full-page and AJAX rows, keeps print IDs distinct, and replaces the JSON only after the unique count matches. A short first-page boundary can be checked against the first page's product-specific official results; unresolved discrepancies fail the batch.

`evidence/catalogue-*.jsonl.gz` preserves the original HTTP response bytes as base64, with URL, timestamp, status and SHA-256. It is versioned source evidence outside the deployed `dist/` directory. Card image files are not archived. The JSON retains card text and source image URLs. `evidence/verification.json` records the current validation scope.

Existing detail Q&A is retained with its original detail timestamp and hash; list-only cards stay `detail_not_checked`, including on repeated collection. Member entrances follow exact official holomem card names, so units and special forms can be separate entrances. Related cards use exact name mentions, not inferred strategy.

The standalone collector is manual; use the validated update pipeline below for the scheduled flow. The Sites source repository and `TELIFUJ/HOLOLIVE` are separate repositories; the new assistant pipeline is synchronized separately from the legacy scripts; Supabase integration is pending. See `dist/roadmap.html` for milestones and evidence gaps.

## Validated update pipeline

`python3 scripts/update_pipeline.py --destination assistant/data` hydrates the previous successful batch, collects the official catalogue and JP/EN Q&A, archives source responses, validates coverage and a 5% count-drop guard, then advances `latest.json`. Use a fresh snapshot directory for new observations. The frontend verifies payload hashes and falls back to its bundled snapshot when GitHub is unavailable.

The repository workflow `.github/workflows/holocard_assistant.yml` runs at 00:30 UTC (08:30 Asia/Taipei), on relevant source pushes, or manually. Failure leaves the last successful manifest intact. Evidence artifacts retain raw source responses for 90 days; data batches remain in Git history. `restore_batch.py` validates a chosen retained batch before changing the pointer.

`collect_rules.py` snapshots complete Japanese and English Q&A search pagination, independent FAQ pages, both comprehensive PDF files and extracted text. QID+related-code correspondence is a candidate cross-language alignment, not proof of semantic equivalence. Chinese summaries are curated drafts bound to exact Japanese text hashes; changed sources invalidate the draft in the UI. Full Chinese rulebook translation and human review remain pending. Supabase is paused and not used.
