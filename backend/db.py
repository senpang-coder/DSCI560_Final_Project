import os

from dotenv import load_dotenv
from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, String, Text, UniqueConstraint, func, inspect, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

load_dotenv()

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "mysql+asyncmy://chatuser:chatpass@localhost:3306/groupchat",
)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped["DateTime"] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    messages = relationship("Message", back_populates="user")
    documents = relationship("Document", back_populates="uploader")
    created_workspaces = relationship("Workspace", back_populates="creator")
    workspace_memberships = relationship("WorkspaceMember", back_populates="user")


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100))
    created_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
    )
    created_at: Mapped["DateTime"] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    creator = relationship("User", back_populates="created_workspaces")
    members = relationship("WorkspaceMember", back_populates="workspace")
    messages = relationship("Message", back_populates="workspace")
    documents = relationship("Document", back_populates="workspace")
    official_sources = relationship(
        "OfficialSource",
        back_populates="workspace",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    tasks = relationship(
        "WorkspaceTask",
        back_populates="workspace",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class WorkspaceMember(Base):
    __tablename__ = "workspace_members"

    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    joined_at: Mapped["DateTime"] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    workspace = relationship("Workspace", back_populates="members")
    user = relationship("User", back_populates="workspace_memberships")


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )
    workspace_id: Mapped[int | None] = mapped_column(
        ForeignKey("workspaces.id"),
        nullable=True,
        index=True,
    )
    content: Mapped[str] = mapped_column(Text())
    is_bot: Mapped[bool] = mapped_column(Boolean(), default=False)
    created_at: Mapped["DateTime"] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    user = relationship("User", back_populates="messages")
    workspace = relationship("Workspace", back_populates="messages")
    attachments = relationship(
        "MessageAttachment",
        back_populates="message",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="MessageAttachment.id",
    )


class MessageAttachment(Base):
    __tablename__ = "message_attachments"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="image",
        server_default="image",
    )
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(80), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger(), nullable=False, default=0)
    created_at: Mapped["DateTime"] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    message = relationship("Message", back_populates="attachments")


class WorkspaceTask(Base):
    __tablename__ = "workspace_tasks"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text(), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="open",
        server_default="open",
        index=True,
    )
    due_at: Mapped["DateTime | None"] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )
    due_text: Mapped[str | None] = mapped_column(String(120), nullable=True)
    assignee_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="manual",
        server_default="manual",
    )
    source_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped["DateTime"] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped["DateTime"] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    workspace = relationship("Workspace", back_populates="tasks")
    creator = relationship("User", foreign_keys=[created_by_user_id])
    source_message = relationship("Message", foreign_keys=[source_message_id])


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "category",
            "filename",
            name="uq_documents_workspace_category_filename",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    filename: Mapped[str] = mapped_column(String(255))
    uploader_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    workspace_id: Mapped[int | None] = mapped_column(
        ForeignKey("workspaces.id"),
        nullable=True,
        index=True,
    )
    category: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        server_default="uncategorized",
        default="uncategorized",
    )
    latest_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("document_versions.id", ondelete="SET NULL", use_alter=True, name="fk_documents_latest_version"),
        nullable=True,
    )
    created_at: Mapped["DateTime"] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    uploader = relationship("User", back_populates="documents")
    workspace = relationship("Workspace", back_populates="documents")
    versions = relationship(
        "DocumentVersion",
        back_populates="document",
        foreign_keys="DocumentVersion.document_id",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    latest_version = relationship(
        "DocumentVersion",
        foreign_keys=[latest_version_id],
        post_update=True,
    )


class DocumentVersion(Base):
    __tablename__ = "document_versions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    uploader_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped["DateTime"] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    document = relationship(
        "Document",
        back_populates="versions",
        foreign_keys=[document_id],
    )
    uploader = relationship("User")


class HiddenMessage(Base):
    __tablename__ = "hidden_messages"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"),
        primary_key=True,
    )


class OfficialSource(Base):
    __tablename__ = "official_sources"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "url_hash",
            name="uq_official_sources_workspace_url_hash",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    url: Mapped[str] = mapped_column(String(512), nullable=False)
    url_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="reference",
        server_default="reference",
    )
    created_at: Mapped["DateTime"] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    workspace = relationship("Workspace", back_populates="official_sources")


engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
)

SessionLocal = async_sessionmaker(
    engine,
    expire_on_commit=False,
    class_=AsyncSession,
)


def _has_column(sync_conn, table_name: str, column_name: str) -> bool:
    inspector = inspect(sync_conn)
    columns = {column["name"] for column in inspector.get_columns(table_name)}
    return column_name in columns


def _has_index(sync_conn, table_name: str, index_name: str) -> bool:
    inspector = inspect(sync_conn)
    indexes = {index["name"] for index in inspector.get_indexes(table_name)}
    return index_name in indexes


def _has_fk(sync_conn, table_name: str, column_name: str, referred_table: str) -> bool:
    inspector = inspect(sync_conn)
    for foreign_key in inspector.get_foreign_keys(table_name):
        if foreign_key.get("referred_table") != referred_table:
            continue
        if column_name in (foreign_key.get("constrained_columns") or []):
            return True
    return False


def _get_unique_like_definitions(sync_conn, table_name: str):
    inspector = inspect(sync_conn)
    seen = set()
    definitions = []

    for constraint in inspector.get_unique_constraints(table_name):
        name = constraint.get("name")
        columns = tuple((constraint.get("column_names") or []))
        key = ("constraint", name, columns)
        if key in seen:
            continue
        seen.add(key)
        definitions.append(
            {
                "kind": "constraint",
                "name": name,
                "columns": columns,
            }
        )

    for index in inspector.get_indexes(table_name):
        if not index.get("unique"):
            continue
        name = index.get("name")
        columns = tuple((index.get("column_names") or []))
        key = ("index", name, columns)
        if key in seen:
            continue
        seen.add(key)
        definitions.append(
            {
                "kind": "index",
                "name": name,
                "columns": columns,
            }
        )

    return definitions


def _has_unique_like(sync_conn, table_name: str, columns: tuple[str, ...]) -> bool:
    normalized_target = tuple(columns)
    for definition in _get_unique_like_definitions(sync_conn, table_name):
        if tuple(definition["columns"]) == normalized_target:
            return True
    return False


def _drop_named_unique_like(sync_conn, table_name: str, definition: dict):
    name = definition.get("name")
    if not name:
        return

    dialect = sync_conn.dialect.name
    if dialect == "mysql":
        sync_conn.execute(text(f"ALTER TABLE {table_name} DROP INDEX {name}"))
        return
    if dialect == "sqlite":
        sync_conn.execute(text(f"DROP INDEX IF EXISTS {name}"))
        return
    if definition.get("kind") == "constraint":
        sync_conn.execute(text(f"ALTER TABLE {table_name} DROP CONSTRAINT {name}"))
    else:
        sync_conn.execute(text(f"DROP INDEX {name}"))


def _ensure_workspace_schema(sync_conn):
    inspector = inspect(sync_conn)
    table_names = set(inspector.get_table_names())

    if "messages" in table_names and not _has_column(sync_conn, "messages", "workspace_id"):
        sync_conn.execute(text("ALTER TABLE messages ADD COLUMN workspace_id INT NULL"))
    if "messages" in table_names and not _has_index(sync_conn, "messages", "ix_messages_workspace_id"):
        sync_conn.execute(text("CREATE INDEX ix_messages_workspace_id ON messages (workspace_id)"))
    if "messages" in table_names and not _has_fk(sync_conn, "messages", "workspace_id", "workspaces"):
        sync_conn.execute(
            text(
                "ALTER TABLE messages "
                "ADD CONSTRAINT fk_messages_workspace_id "
                "FOREIGN KEY (workspace_id) REFERENCES workspaces (id)"
            )
        )

    if "documents" in table_names and not _has_column(sync_conn, "documents", "workspace_id"):
        sync_conn.execute(text("ALTER TABLE documents ADD COLUMN workspace_id INT NULL"))
    if "documents" in table_names and not _has_index(sync_conn, "documents", "ix_documents_workspace_id"):
        sync_conn.execute(text("CREATE INDEX ix_documents_workspace_id ON documents (workspace_id)"))
    if "documents" in table_names and not _has_fk(sync_conn, "documents", "workspace_id", "workspaces"):
        sync_conn.execute(
            text(
                "ALTER TABLE documents "
                "ADD CONSTRAINT fk_documents_workspace_id "
                "FOREIGN KEY (workspace_id) REFERENCES workspaces (id)"
            )
        )


def _ensure_document_version_schema(sync_conn):
    """Add A1 fields to documents and ensure document_versions exists."""
    inspector = inspect(sync_conn)
    table_names = set(inspector.get_table_names())

    if "documents" in table_names and not _has_column(sync_conn, "documents", "category"):
        sync_conn.execute(
            text(
                "ALTER TABLE documents "
                "ADD COLUMN category VARCHAR(50) NOT NULL DEFAULT 'uncategorized'"
            )
        )

    if "documents" in table_names and not _has_column(sync_conn, "documents", "latest_version_id"):
        sync_conn.execute(
            text("ALTER TABLE documents ADD COLUMN latest_version_id INT NULL")
        )

    # document_versions is created by Base.metadata.create_all; FK back to it may need to be added.
    # Refresh inspector after potential create_all run.
    inspector = inspect(sync_conn)
    table_names = set(inspector.get_table_names())
    if (
        "documents" in table_names
        and "document_versions" in table_names
        and not _has_fk(sync_conn, "documents", "latest_version_id", "document_versions")
    ):
        sync_conn.execute(
            text(
                "ALTER TABLE documents "
                "ADD CONSTRAINT fk_documents_latest_version "
                "FOREIGN KEY (latest_version_id) REFERENCES document_versions (id) "
                "ON DELETE SET NULL"
            )
        )


def _ensure_document_uniqueness_schema(sync_conn):
    inspector = inspect(sync_conn)
    table_names = set(inspector.get_table_names())
    if "documents" not in table_names:
        return

    old_scope = ("workspace_id", "filename")
    new_scope = ("workspace_id", "category", "filename")

    for definition in _get_unique_like_definitions(sync_conn, "documents"):
        if (
            definition.get("name") == "uq_documents_workspace_filename"
            or tuple(definition.get("columns") or ()) == old_scope
        ):
            _drop_named_unique_like(sync_conn, "documents", definition)

    if _has_unique_like(sync_conn, "documents", new_scope):
        return

    duplicate_rows = sync_conn.execute(
        text(
            "SELECT workspace_id, category, filename, COUNT(*) AS row_count "
            "FROM documents "
            "WHERE workspace_id IS NOT NULL "
            "GROUP BY workspace_id, category, filename "
            "HAVING COUNT(*) > 1 "
            "LIMIT 5"
        )
    ).fetchall()
    if duplicate_rows:
        formatted = ", ".join(
            f"(workspace_id={row[0]}, category={row[1]!r}, filename={row[2]!r}, count={row[3]})"
            for row in duplicate_rows
        )
        raise RuntimeError(
            "[schema repair] cannot add documents uniqueness scope "
            "(workspace_id, category, filename) because duplicate logical documents already exist: "
            f"{formatted}"
        )

    dialect = sync_conn.dialect.name
    if dialect == "mysql":
        sync_conn.execute(
            text(
                "ALTER TABLE documents "
                "ADD CONSTRAINT uq_documents_workspace_category_filename "
                "UNIQUE (workspace_id, category, filename)"
            )
        )
    elif dialect == "sqlite":
        sync_conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS "
                "uq_documents_workspace_category_filename "
                "ON documents (workspace_id, category, filename)"
            )
        )
    else:
        sync_conn.execute(
            text(
                "CREATE UNIQUE INDEX uq_documents_workspace_category_filename "
                "ON documents (workspace_id, category, filename)"
            )
        )


def _ensure_workspace_task_schema(sync_conn):
    inspector = inspect(sync_conn)
    table_names = set(inspector.get_table_names())
    if "workspace_tasks" not in table_names:
        return

    columns = {column["name"] for column in inspector.get_columns("workspace_tasks")}

    if "due_text" not in columns:
        sync_conn.execute(text("ALTER TABLE workspace_tasks ADD COLUMN due_text VARCHAR(120) NULL"))
    if "assignee_name" not in columns:
        sync_conn.execute(text("ALTER TABLE workspace_tasks ADD COLUMN assignee_name VARCHAR(120) NULL"))
    if "source_type" not in columns:
        sync_conn.execute(
            text(
                "ALTER TABLE workspace_tasks "
                "ADD COLUMN source_type VARCHAR(50) NOT NULL DEFAULT 'manual'"
            )
        )
    if "source_message_id" not in columns:
        sync_conn.execute(text("ALTER TABLE workspace_tasks ADD COLUMN source_message_id INT NULL"))
    if "created_by_user_id" not in columns:
        sync_conn.execute(text("ALTER TABLE workspace_tasks ADD COLUMN created_by_user_id INT NULL"))
    if "updated_at" not in columns:
        sync_conn.execute(text("ALTER TABLE workspace_tasks ADD COLUMN updated_at DATETIME NULL"))
        sync_conn.execute(text("UPDATE workspace_tasks SET updated_at = created_at WHERE updated_at IS NULL"))

    if not _has_index(sync_conn, "workspace_tasks", "ix_workspace_tasks_workspace_id"):
        sync_conn.execute(
            text("CREATE INDEX ix_workspace_tasks_workspace_id ON workspace_tasks (workspace_id)")
        )
    if not _has_index(sync_conn, "workspace_tasks", "ix_workspace_tasks_status"):
        sync_conn.execute(text("CREATE INDEX ix_workspace_tasks_status ON workspace_tasks (status)"))
    if not _has_index(sync_conn, "workspace_tasks", "ix_workspace_tasks_due_at"):
        sync_conn.execute(text("CREATE INDEX ix_workspace_tasks_due_at ON workspace_tasks (due_at)"))
    if not _has_index(sync_conn, "workspace_tasks", "ix_workspace_tasks_source_message_id"):
        sync_conn.execute(
            text(
                "CREATE INDEX ix_workspace_tasks_source_message_id "
                "ON workspace_tasks (source_message_id)"
            )
        )


def _ensure_message_attachment_schema(sync_conn):
    inspector = inspect(sync_conn)
    table_names = set(inspector.get_table_names())
    if "message_attachments" not in table_names:
        return

    if not _has_index(sync_conn, "message_attachments", "ix_message_attachments_message_id"):
        sync_conn.execute(
            text(
                "CREATE INDEX ix_message_attachments_message_id "
                "ON message_attachments (message_id)"
            )
        )

    if not _has_fk(sync_conn, "message_attachments", "message_id", "messages"):
        sync_conn.execute(
            text(
                "ALTER TABLE message_attachments "
                "ADD CONSTRAINT fk_message_attachments_message_id "
                "FOREIGN KEY (message_id) REFERENCES messages (id) "
                "ON DELETE CASCADE"
            )
        )


def _ensure_official_source_schema(sync_conn):
    inspector = inspect(sync_conn)
    table_names = set(inspector.get_table_names())
    if "official_sources" not in table_names:
        return

    columns = {column["name"] for column in inspector.get_columns("official_sources")}

    if "title" not in columns:
        sync_conn.execute(text("ALTER TABLE official_sources ADD COLUMN title VARCHAR(255) NULL"))
    if "role" not in columns:
        sync_conn.execute(
            text(
                "ALTER TABLE official_sources "
                "ADD COLUMN role VARCHAR(50) NOT NULL DEFAULT 'reference'"
            )
        )
    if "url_hash" not in columns:
        sync_conn.execute(text("ALTER TABLE official_sources ADD COLUMN url_hash VARCHAR(64) NULL"))
        sync_conn.execute(
            text(
                "UPDATE official_sources "
                "SET url_hash = LOWER(SHA2(TRIM(url), 256)) "
                "WHERE url_hash IS NULL OR url_hash = ''"
            )
        )
        sync_conn.execute(
            text("ALTER TABLE official_sources MODIFY COLUMN url_hash VARCHAR(64) NOT NULL")
        )

    if not _has_index(sync_conn, "official_sources", "ix_official_sources_workspace_id"):
        sync_conn.execute(
            text(
                "CREATE INDEX ix_official_sources_workspace_id "
                "ON official_sources (workspace_id)"
            )
        )
    if not _has_index(sync_conn, "official_sources", "ix_official_sources_url_hash"):
        sync_conn.execute(
            text(
                "CREATE INDEX ix_official_sources_url_hash "
                "ON official_sources (url_hash)"
            )
        )

    unique_scope = ("workspace_id", "url_hash")
    if not _has_unique_like(sync_conn, "official_sources", unique_scope):
        dialect = sync_conn.dialect.name
        if dialect == "mysql":
            sync_conn.execute(
                text(
                    "ALTER TABLE official_sources "
                    "ADD CONSTRAINT uq_official_sources_workspace_url_hash "
                    "UNIQUE (workspace_id, url_hash)"
                )
            )
        else:
            sync_conn.execute(
                text(
                    "CREATE UNIQUE INDEX uq_official_sources_workspace_url_hash "
                    "ON official_sources (workspace_id, url_hash)"
                )
            )


def _detect_and_maybe_migrate_legacy_documents(sync_conn):
    """
    A1 legacy detection: if documents has rows but document_versions is empty,
    that means the pre-A1 overwrite-based upload path populated the documents
    table but no DocumentVersion rows exist yet.

    Fail fast with a descriptive RuntimeError unless AUTO_MIGRATE_DOCS=1 is set,
    in which case each legacy Document row is promoted to a v1 DocumentVersion
    that points at its existing on-disk file (hash computed from disk bytes).
    """
    inspector = inspect(sync_conn)
    table_names = set(inspector.get_table_names())
    if "documents" not in table_names or "document_versions" not in table_names:
        return

    doc_count = sync_conn.execute(text("SELECT COUNT(*) FROM documents")).scalar() or 0
    dv_count = sync_conn.execute(text("SELECT COUNT(*) FROM document_versions")).scalar() or 0
    if doc_count == 0 or dv_count > 0:
        return

    auto = os.getenv("AUTO_MIGRATE_DOCS", "").strip() == "1"
    if not auto:
        raise RuntimeError(
            "\n[A1 legacy detection]\n"
            f"  detected: documents has {doc_count} row(s) but document_versions is empty.\n"
            "  why this blocks startup:\n"
            "    The pre-A1 upload path overwrote files in place without creating\n"
            "    DocumentVersion rows. If we keep going, list/download/versions\n"
            "    endpoints will return empty results and the latest-only RAG query\n"
            "    will skip every legacy Document.\n"
            "  you can unblock by one of:\n"
            "    (a) clear the old data:\n"
            "          mysql> DELETE FROM documents;\n"
            "          then manually clear admitassist/backend/uploads/\n"
            "    (b) auto-migrate: set AUTO_MIGRATE_DOCS=1 in the environment and\n"
            "        restart. Each existing Document row becomes a v1 DocumentVersion\n"
            "        pointing at the current on-disk file, with SHA-256 recomputed.\n"
        )

    # AUTO_MIGRATE_DOCS=1 path: promote each Document to v1.
    import hashlib

    base_dir = os.path.dirname(os.path.abspath(__file__))
    upload_dir = os.path.join(base_dir, "uploads")

    rows = sync_conn.execute(
        text(
            "SELECT id, filename, uploader_id, workspace_id "
            "FROM documents WHERE latest_version_id IS NULL"
        )
    ).fetchall()

    for row in rows:
        doc_id = row[0]
        stored_name = row[1]
        uploader_id = row[2]

        disk_path = os.path.join(upload_dir, stored_name)
        if not os.path.exists(disk_path):
            raise RuntimeError(
                f"[A1 auto-migrate] document id={doc_id} filename={stored_name!r} "
                f"is missing from {upload_dir}. Cannot compute hash. "
                "Either restore the file or clear the orphan row, then restart."
            )
        with open(disk_path, "rb") as handle:
            file_hash = hashlib.sha256(handle.read()).hexdigest()

        # Best-effort logical filename: strip ws{n}__ prefix if present.
        original_filename = stored_name
        if stored_name.startswith("ws") and "__" in stored_name:
            original_filename = stored_name.split("__", 1)[1]

        sync_conn.execute(
            text(
                "INSERT INTO document_versions "
                "(document_id, version_number, stored_filename, original_filename, "
                " file_hash, uploader_id, created_at) "
                "VALUES (:doc_id, 1, :stored, :original, :hash, :uploader, NOW())"
            ),
            {
                "doc_id": doc_id,
                "stored": stored_name,
                "original": original_filename,
                "hash": file_hash,
                "uploader": uploader_id,
            },
        )
        new_dv_id = sync_conn.execute(text("SELECT LAST_INSERT_ID()")).scalar()

        sync_conn.execute(
            text(
                "UPDATE documents SET filename = :logical, latest_version_id = :dv_id "
                "WHERE id = :doc_id"
            ),
            {"logical": original_filename, "dv_id": new_dv_id, "doc_id": doc_id},
        )


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_ensure_workspace_schema)
        await conn.run_sync(_ensure_document_version_schema)
        await conn.run_sync(_ensure_document_uniqueness_schema)
        await conn.run_sync(_ensure_workspace_task_schema)
        await conn.run_sync(_ensure_message_attachment_schema)
        await conn.run_sync(_ensure_official_source_schema)
        await conn.run_sync(_detect_and_maybe_migrate_legacy_documents)
