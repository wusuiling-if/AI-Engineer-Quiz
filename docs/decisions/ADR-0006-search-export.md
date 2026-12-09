# ADR-0006: Shared asset predicates and synchronous CSV export

The search list and export must select and order the same assets. Keep a single
parameterized SQL predicate builder in `search.py`, used by both routes. Use
EXISTS for collection/tag membership so rows remain unique. Include tags are
conjoined; excluded tags use NOT EXISTS. Keep the existing FTS fields, porter
unicode61 tokenizer, and safe prefix term conversion. Nonblank punctuation with
no terms returns no matches instead of an invalid FTS expression.

Created time sorting adds the unique asset ID in the same direction. Offset
pagination is adequate for the assignment's unchanged-data contract. No snapshot
is promised across HTTP requests. API pagination is validated with 422 responses.

Export reads an ordered SQL cursor, aggregates sorted tag names as JSON, and
writes CSV with Python's csv module. The HTTP response is buffered in memory.
This avoids a new job service and streaming connection/thread lifetime issues;
large production exports would need a streamed temporary file or async jobs.
UTF-8 BOM improves spreadsheet compatibility. Tags are JSON arrays within a CSV
cell so commas and quotes in a tag remain unambiguous. Values are preserved,
including spreadsheet formula prefixes; consumers of untrusted catalogs should
import these columns as text rather than evaluate formulas.

The web client keeps one filter state and serializes it for list and export.
Filter edits immediately invalidate old requests, including during debounce;
AbortController saves work and a generation counter rejects late responses even
when cancellation loses a race. Empty, loading and failed states do not retain
old results. Facet counts are explicitly labeled catalog totals.

No new runtime dependencies or frontend build. Optional Playwright development
tests use disposable data and a separate headless browser profile. Semantic
search stays in the internal module for upstream compatibility, but this page
and its list/export API accept keyword mode only, as allowed by the quiz.
