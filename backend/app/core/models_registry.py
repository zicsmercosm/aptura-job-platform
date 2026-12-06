"""Import every model so SQLAlchemy metadata (and Alembic autogenerate) sees all tables."""
from app.modules.applications import models as _applications  # noqa: F401
from app.modules.assessments import models as _assessments  # noqa: F401
from app.modules.audit import models as _audit  # noqa: F401
from app.modules.auth import models as _auth  # noqa: F401
from app.modules.experts import models as _experts  # noqa: F401
from app.modules.jobs import models as _jobs  # noqa: F401
from app.modules.notifications import models as _notifications  # noqa: F401
from app.modules.onboarding import models as _onboarding  # noqa: F401
from app.modules.outbox import models as _outbox  # noqa: F401
from app.modules.pools import models as _pools  # noqa: F401
from app.modules.projects import models as _projects  # noqa: F401
from app.modules.ai_usage import models as _ai_usage  # noqa: F401
from app.modules.compliance import models as _compliance  # noqa: F401
from app.modules.workforce import models as _workforce  # noqa: F401
from app.modules.sourcing import models as _sourcing  # noqa: F401
from app.modules.hub import models as _hub  # noqa: F401
from app.modules.earnings import models as _earnings  # noqa: F401
