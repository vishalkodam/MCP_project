"""Document MCP server.

Exposes document tools, resources and prompts over the Model Context Protocol
using FastMCP.

Run over stdio (default — used by the chat CLI)::

    python mcp_server.py

Run over Streamable HTTP (for remote clients such as Claude Desktop)::

    python mcp_server.py --transport http --host 0.0.0.0 --port 8000

``--host`` defaults to 127.0.0.1 (or ``$MCP_HOST``); bind 0.0.0.0 inside a
container so the published port is reachable — see ``Dockerfile``.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
from pathlib import Path

from fastmcp import Context, FastMCP
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

DOCS_DIR = Path(os.getenv("DOCS_DIR", Path(__file__).resolve().parent / "docs"))
TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".rst"}


class DocumentStore:
    """Reads documents from a directory on disk.

    Plain text and Markdown are read directly; PDF and Word documents are
    parsed with optional dependencies (``pypdf`` / ``python-docx``).
    """

    def __init__(self, docs_dir: Path = DOCS_DIR) -> None:
        self.docs_dir = docs_dir
        self.docs_dir.mkdir(parents=True, exist_ok=True)

    def list_ids(self) -> list[str]:
        """Return the sorted IDs (file names) of all documents."""
        return sorted(
            p.name for p in self.docs_dir.iterdir() if p.is_file() and not p.name.startswith(".")
        )

    def read(self, doc_id: str) -> str:
        """Return the full text of a document."""
        path = self._resolve(doc_id)
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            return self._read_pdf(path)
        if suffix == ".docx":
            return self._read_docx(path)
        return path.read_text(encoding="utf-8")

    def edit(self, doc_id: str, old_string: str, new_string: str) -> str:
        """Replace ``old_string`` with ``new_string`` in a text document.

        Returns the updated document content.
        """
        path = self._resolve(doc_id)
        if path.suffix.lower() not in TEXT_SUFFIXES:
            raise ValueError(f"Editing is only supported for text documents, not {doc_id}")
        content = path.read_text(encoding="utf-8")
        if old_string not in content:
            raise ValueError(f"Text to replace was not found in {doc_id}")
        path.write_text(content.replace(old_string, new_string), encoding="utf-8")
        return path.read_text(encoding="utf-8")

    def append(self, doc_id: str, text: str) -> str:
        """Append ``text`` to the end of a text document, verbatim.

        Returns the updated document content.
        """
        path = self._resolve(doc_id)
        if path.suffix.lower() not in TEXT_SUFFIXES:
            raise ValueError(f"Appending is only supported for text documents, not {doc_id}")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text)
        return path.read_text(encoding="utf-8")

    def validate_new(self, doc_id: str) -> None:
        """Raise unless ``doc_id`` names a new, creatable text document."""
        if not doc_id or "/" in doc_id or "\\" in doc_id or doc_id.startswith("."):
            raise ValueError(f"Invalid document id: {doc_id!r}")
        path = self.docs_dir / doc_id
        if path.exists():
            raise ValueError(f"Document {doc_id} already exists.")
        if path.suffix.lower() not in TEXT_SUFFIXES:
            raise ValueError(f"Creating is only supported for text documents, not {doc_id}")

    def create(self, doc_id: str, content: str = "") -> str:
        """Create a new text document with ``content``.

        Returns the written content. Raises if the id is invalid, the file
        already exists, or the suffix is not a text type.
        """
        self.validate_new(doc_id)
        path = self.docs_dir / doc_id
        path.write_text(content, encoding="utf-8")
        return content

    def stats(self, doc_id: str) -> "DocStats":
        """Return word count, byte size, and file type of a document."""
        path = self._resolve(doc_id)
        size_bytes = path.stat().st_size
        suffix = path.suffix.lower()
        try:
            text = self.read(doc_id)
        except Exception as exc:  # unreadable content — still report size and type
            logger.debug("Could not extract text from %s: %s", doc_id, exc)
            text = ""
        return DocStats(
            doc_id=doc_id,
            word_count=len(text.split()),
            size_bytes=size_bytes,
            file_type=suffix.lstrip(".") or "unknown",
        )

    def _resolve(self, doc_id: str) -> Path:
        if not doc_id or "/" in doc_id or "\\" in doc_id or doc_id.startswith("."):
            raise ValueError(f"Invalid document id: {doc_id!r}")
        path = self.docs_dir / doc_id
        if not path.is_file():
            raise ValueError(f"Document {doc_id} not found.")
        return path

    @staticmethod
    def _read_pdf(path: Path) -> str:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return "\n\n".join(page.extract_text() or "" for page in reader.pages)

    @staticmethod
    def _read_docx(path: Path) -> str:
        from docx import Document

        doc = Document(str(path))
        return "\n".join(paragraph.text for paragraph in doc.paragraphs)


store = DocumentStore()

mcp = FastMCP("DocumentMCP")


class EditResult(BaseModel):
    """Structured result of an edit_document call."""

    doc_id: str = Field(description="ID of the edited document.")
    updated_content: str = Field(description="Full updated content of the document.")


class AppendResult(BaseModel):
    """Structured result of an append_to_doc call."""

    doc_id: str = Field(description="ID of the document appended to.")
    updated_content: str = Field(description="Full updated content of the document.")


class CreateResult(BaseModel):
    """Structured result of a create_doc call."""

    doc_id: str = Field(description="ID of the document to create.")
    created: bool = Field(description="True when the document was created.")
    content: str = Field(description="Content of the created document; empty when not created.")


class DocStats(BaseModel):
    """Structured result of a get_doc_stats call."""

    doc_id: str = Field(description="ID of the document.")
    word_count: int = Field(description="Words in the document's extracted text.")
    size_bytes: int = Field(description="File size on disk, in bytes.")
    file_type: str = Field(description="File suffix without the dot, e.g. md, txt, pdf.")


class DocsChanges(BaseModel):
    """What changed in ``docs/`` since the last refresh."""

    added: list[str] = Field(description="Documents created since the last refresh.")
    modified: list[str] = Field(description="Documents changed since the last refresh.")
    removed: list[str] = Field(description="Documents deleted since the last refresh.")
    documents: list[str] = Field(description="Current document IDs, sorted.")


class DocsWatcher:
    """Polls a docs directory for file changes, without new dependencies.

    The snapshot maps each visible file name to its ``(mtime_ns, size)``
    fingerprint — cheap to compute, and size alone catches most edits even
    when the filesystem timestamp granularity is coarse. The ``docs://``
    resources already read the directory live on every call, so the watcher
    exists to *report* what changed, not to make the list itself fresh.
    """

    def __init__(self, docs_dir: Path = DOCS_DIR) -> None:
        self.docs_dir = docs_dir
        self._last = self._snapshot()

    def _snapshot(self) -> dict[str, tuple[int, int]]:
        if not self.docs_dir.is_dir():
            return {}
        fingerprint = {}
        for path in self.docs_dir.iterdir():
            if path.is_file() and not path.name.startswith("."):
                stat = path.stat()
                fingerprint[path.name] = (stat.st_mtime_ns, stat.st_size)
        return fingerprint

    def poll(self) -> DocsChanges:
        """Return changes since the last poll and advance the snapshot."""
        current = self._snapshot()
        added = sorted(name for name in current if name not in self._last)
        removed = sorted(name for name in self._last if name not in current)
        modified = sorted(
            name for name in current if name in self._last and current[name] != self._last[name]
        )
        self._last = current
        return DocsChanges(
            added=added,
            modified=modified,
            removed=removed,
            documents=sorted(current),
        )


watcher = DocsWatcher(store.docs_dir)


@mcp.tool()
def read_doc_contents(
    doc_id: str = Field(description="The ID of the document to read."),
) -> str:
    """Read the contents of a document and return it as a string."""
    return store.read(doc_id)


@mcp.tool()
def edit_document(
    doc_id: str = Field(description="ID of the document to edit."),
    old_string: str = Field(
        description="The text to replace. Must match exactly, including whitespace."
    ),
    new_string: str = Field(description="The new text to insert in place of the old text."),
) -> EditResult:
    """Edit a text document by replacing a string. Returns the updated content."""
    return EditResult(doc_id=doc_id, updated_content=store.edit(doc_id, old_string, new_string))


@mcp.tool()
def append_to_doc(
    doc_id: str = Field(description="ID of the document to append to."),
    text: str = Field(description="Text to append to the end of the document, verbatim."),
) -> AppendResult:
    """Append text to the end of a text document. Returns the updated content."""
    return AppendResult(doc_id=doc_id, updated_content=store.append(doc_id, text))


@mcp.tool()
async def create_doc(
    doc_id: str = Field(description="ID (file name) of the document to create."),
    content: str = Field(default="", description="Initial content of the document."),
    *,
    ctx: Context,  # injected by FastMCP; excluded from the tool schema
) -> CreateResult:
    """Create a new text document — but only after the user confirms the name.

    Elicitation example: the server asks the client mid-call to confirm the
    file name. The name is validated before prompting, so an existing or
    invalid name fails fast without asking. A declined, cancelled, or
    negative answer creates nothing and returns ``created=False``. Clients
    that do not support elicitation get a tool error instead.
    """
    store.validate_new(doc_id)
    result = await ctx.elicit(
        f"Create a new document named {doc_id!r}?",
        bool,
        response_title="Confirm creation",
    )
    if result.action != "accept" or not result.data:
        return CreateResult(doc_id=doc_id, created=False, content="")
    return CreateResult(doc_id=doc_id, created=True, content=store.create(doc_id, content))


@mcp.tool()
def search_documents(
    query: str = Field(description="Text to search for across all documents."),
    regex: bool = Field(
        default=False,
        description="Treat the query as a regular expression instead of plain text.",
    ),
) -> list[str]:
    """Search every document for a text query. Returns the matching document IDs."""
    matches: list[str] = []
    pattern = None
    if regex:
        try:
            pattern = re.compile(query, re.IGNORECASE)
        except re.error as exc:
            raise ValueError(f"Invalid regular expression {query!r}: {exc}") from exc
        match = lambda text: pattern.search(text) is not None  # noqa: E731
    else:
        needle = query.lower()
        match = lambda text: needle in text.lower()  # noqa: E731
    for doc_id in store.list_ids():
        try:
            if match(store.read(doc_id)):
                matches.append(doc_id)
        except Exception as exc:  # unreadable file — skip, don't fail the search
            logger.warning("Skipping %s during search: %s", doc_id, exc)
    return matches


@mcp.tool()
def get_doc_stats(
    doc_id: str = Field(description="The ID of the document to inspect."),
) -> DocStats:
    """Return word count, size in bytes, and file type for a document."""
    return store.stats(doc_id)


@mcp.tool()
def refresh_docs() -> DocsChanges:
    """Check ``docs/`` for changes since the last refresh.

    Returns the documents added, modified, or removed since the last call,
    plus the current document list. The ``docs://documents`` resource itself
    is already read live from disk on every call; this tool tells a client
    *what* changed, so it can re-fetch only the affected documents.
    """
    return watcher.poll()


@mcp.resource("docs://documents", mime_type="application/json")
def list_docs() -> list[str]:
    """List the IDs of all available documents."""
    return store.list_ids()


@mcp.resource("docs://documents/{doc_id}", mime_type="text/plain")
def fetch_doc(doc_id: str) -> str:
    """Fetch the full text of a single document."""
    return store.read(doc_id)


@mcp.prompt()
def format(
    doc_id: str = Field(description="The ID of the document to format."),
) -> str:
    """Rewrite a document's contents in clean Markdown format."""
    return f"""Your goal is to reformat a document using Markdown syntax.

The id of the document you need to reformat is:
<document id>
{doc_id}
</document id>

Add headers, bullet points, tables, etc. as necessary. Feel free to add extra
whitespace as needed. Use the 'edit_document' tool to make changes to the
document. Once you are done, return the updated document.
"""


@mcp.prompt()
def summarize(
    doc_id: str = Field(description="The ID of the document to summarize."),
) -> str:
    """Summarize a document into a few bullet points."""
    return f"""Summarize the following document in 3-5 concise bullet points,
capturing the key facts and any action items.

The id of the document to summarize is:
<document id>
{doc_id}
</document id>

Use the 'read_doc_contents' tool to read it first if you don't already have
its contents.
"""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse server CLI args; each flag falls back to its ``MCP_*`` env var."""
    parser = argparse.ArgumentParser(description="Document MCP server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default=os.getenv("MCP_TRANSPORT", "stdio"),
        help="Transport to serve on (default: stdio).",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("MCP_HOST", "127.0.0.1"),
        help="Host for the http transport (default: 127.0.0.1; use 0.0.0.0 in Docker).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("MCP_PORT", "8000")),
        help="Port for the http transport (default: 8000).",
    )
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()

    if args.transport == "http":
        mcp.run(transport="http", host=args.host, port=args.port)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
