"""Imports every ORM model so metadata is complete (Alembic, tests)."""

from app.modules.agents import models as _agents  # noqa: F401
from app.modules.assistants import models as _assistants  # noqa: F401
from app.modules.audit import models as _audit  # noqa: F401
from app.modules.auth import models as _auth  # noqa: F401
from app.modules.billing import models as _billing  # noqa: F401
from app.modules.chat import models as _chat  # noqa: F401
from app.modules.evals import models as _evals  # noqa: F401
from app.modules.ingestion import models as _ingestion  # noqa: F401
from app.modules.knowledge import models as _knowledge  # noqa: F401
from app.modules.mcp import models as _mcp  # noqa: F401
from app.modules.memory import models as _memory  # noqa: F401
from app.modules.observability import models as _observability  # noqa: F401
from app.modules.orgs import models as _orgs  # noqa: F401
from app.modules.tools import models as _tools  # noqa: F401
from app.modules.workspaces import models as _workspaces  # noqa: F401
