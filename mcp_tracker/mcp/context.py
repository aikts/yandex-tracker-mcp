from dataclasses import dataclass

from mcp_tracker.tracker.proto.attachments import AttachmentsProtocol
from mcp_tracker.tracker.proto.boards import BoardsProtocol
from mcp_tracker.tracker.proto.components import ComponentsProtocol
from mcp_tracker.tracker.proto.entities import EntitiesProtocol
from mcp_tracker.tracker.proto.fields import GlobalDataProtocol
from mcp_tracker.tracker.proto.issues import IssueProtocol
from mcp_tracker.tracker.proto.queues import QueuesProtocol
from mcp_tracker.tracker.proto.templates import TemplatesProtocol
from mcp_tracker.tracker.proto.users import UsersProtocol


@dataclass
class AppContext:
    attachments: AttachmentsProtocol
    queues: QueuesProtocol
    issues: IssueProtocol
    fields: GlobalDataProtocol
    templates: TemplatesProtocol
    users: UsersProtocol
    entities: EntitiesProtocol
    boards: BoardsProtocol
    components: ComponentsProtocol
