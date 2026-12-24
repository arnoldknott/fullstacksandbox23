import uuid
from datetime import datetime
from typing import ClassVar, List, Literal, Optional

from pydantic import BaseModel, model_validator
from sqlalchemy import Index, UniqueConstraint, text
from sqlmodel import Field, SQLModel

# if TYPE_CHECKING:
from core.types import Action, CurrentUserData, IdentityType, KebabCase, ResourceType


class IdentifierTypeLink(SQLModel, table=True):
    """Model for resource types"""

    id: uuid.UUID = Field(primary_key=True)
    type: str = Field(index=True)

    # TBD: is there another way to define the type of the column?
    @model_validator(mode="after")
    def validate_type(self):
        if (self.type not in IdentityType.list()) and (
            self.type not in ResourceType.list()
        ):
            raise ValueError("Invalid type")
        return self


# region Access


class AccessPolicyCreate(SQLModel):
    """Create model for access policies"""

    identity_id: Optional[uuid.UUID] = None
    resource_id: uuid.UUID
    action: Action
    public: bool = Field(
        default=False,
        description="Set to true, if the resource is public and does not require any access control.",
    )

    @model_validator(mode="after")
    def either_identity_assignment_or_public(self):
        """Validates either identity is assigned or resource is public"""
        if self.public is True:
            if self.identity_id is not None:
                raise ValueError("No identity can be assigned to a public resource.")
        else:
            if self.identity_id is None:
                raise ValueError(
                    "An identity must be assigned to a non-public resource."
                )
        return self


class AccessPolicy(AccessPolicyCreate, table=True):
    """Table for access control"""

    id: Optional[int] = Field(default=None, primary_key=True)
    identity_id: Optional[uuid.UUID] = Field(
        default=None, foreign_key="identifiertypelink.id", index=True
    )
    resource_id: uuid.UUID = Field(foreign_key="identifiertypelink.id", index=True)
    action: "Action" = Field()

    # consider refactoring into a unique constraint for identity_id, resource_id only - highest access level only:
    __table_args__ = (
        UniqueConstraint("identity_id", "resource_id"),
        Index(
            "uq_access_policy_public_resource",
            "resource_id",
            unique=True,
            postgresql_where=text("identity_id IS NULL"),
        ),
    )


class AccessPolicyUpdate(AccessPolicyCreate):
    """Update model for access policies"""

    action: Optional[Action] = None  # type: ignore[assignment]
    new_action: Action


class AccessPolicyRead(AccessPolicyCreate):
    """Read model for access policies"""

    id: int


class AccessPolicyDelete(SQLModel):
    """Delete model for access policies"""

    identity_id: Optional[uuid.UUID] = None
    resource_id: Optional[uuid.UUID] = None
    action: Optional[Action] = None
    public: Optional[bool] = None

    @model_validator(mode="after")
    def if_public_resource_id_required(self):
        """Validates either identity is assigned or resource is public"""
        if self.public is True and self.resource_id is None:
            raise ValueError("Only one public resource can be deleted at a time.")
        return self

    @model_validator(mode="after")
    def either_resource_id_or_identity_id_required(self):
        """Validates either identity is assigned or resource is public"""
        if self.resource_id is None and self.identity_id is None:
            raise ValueError(
                "Either resource_id or identity_id required when deleting policies."
            )
        return self


# TBD: refactor into either using it on all CRUD operations (create, read, update and delete) or not at all
class AccessRequest(BaseModel):
    """Model for the access request"""

    # for admin access resource_id and action can be None!
    current_user: Optional[CurrentUserData]
    resource_id: Optional[uuid.UUID]
    action: Optional[Action]


# No update model for access policies: once created, they should not be updated, only deleted to keep loggings consistent.

# Maybe the logs should just be derived from the AccessRequests and add the status code?


class AccessLogCreate(SQLModel):
    """Create model for access attempt logs"""

    identity_id: Optional[uuid.UUID] = None
    resource_id: uuid.UUID
    action: Action
    status_code: int


class AccessLog(AccessLogCreate, table=True):
    """Table for logging actual access attempts"""

    id: Optional[int] = Field(default=None, primary_key=True)
    identity_id: Optional[uuid.UUID] = Field(
        default=None, foreign_key="identifiertypelink.id", index=True
    )
    resource_id: uuid.UUID = Field(foreign_key="identifiertypelink.id", index=True)
    action: "Action" = Field(index=True)
    time: datetime = Field(default_factory=datetime.now, index=True)
    status_code: int = Field()

    __table_args__ = (
        Index(
            "ix_accesslog_created_resource_time",
            "resource_id",
            "time",
            postgresql_where=text("action = 'own' AND status_code = 201"),
        ),
        Index(
            "ix_accesslog_modified_resource_time",
            "resource_id",
            "time",
            postgresql_where=text("action = 'write' AND status_code = 200"),
        ),
    )


class AccessLogRead(AccessLogCreate):
    """Read model access attempt logs"""

    id: int
    time: datetime


# endregion Access


# region hierarchies


class BaseHierarchy:
    """Class to define the hierarchy of the entities"""

    relations: ClassVar = {}

    @classmethod
    def get_allowed_children_types(cls, entity_type: str) -> List[str]:
        return cls.relations.get(entity_type, [])


class BaseHierarchyCreate(SQLModel):
    """Create model for entity hierarchy"""

    parent_id: uuid.UUID
    child_id: uuid.UUID
    inherit: bool = Field(
        default=False,
        description="Set to true, if the child inherits permissions from this parent.",
    )
    label: Optional[KebabCase] = Field(default=None, index=True)

    @model_validator(mode="after")
    def not_child_to_self(self):
        """Validates that the parent is not child to itself"""
        if self.parent_id == self.child_id:
            raise ValueError("An entity cannot be its own child.")
        return self


class HierarchyUpdateBody(SQLModel):
    """Fields that can be changed on a hierarchy relationship."""

    model_config = {"extra": "forbid"}

    inherit: Optional[bool] = None
    label: Optional[KebabCase] = None


class BaseHierarchyUpdate(HierarchyUpdateBody):
    """Identifies a relationship and the fields to update."""

    parent_id: uuid.UUID
    child_id: uuid.UUID


class BaseHierarchyDelete(SQLModel):
    """Delete model for entity hierarchy"""

    parent_id: Optional[uuid.UUID] = None
    child_id: Optional[uuid.UUID] = None

    @model_validator(mode="after")
    def at_least_parent_or_child_id_required(self):
        """Validates that at least parent_id or child_id is provided"""
        if self.parent_id is None and self.child_id is None:
            raise ValueError("At least parent_id or child_id must be provided.")
        return self


class ResourceHierarchy(BaseHierarchyCreate, BaseHierarchy, table=True):
    """Table for resource hierarchy and its types"""

    parent_id: uuid.UUID = Field(primary_key=True)
    child_id: uuid.UUID = Field(primary_key=True)
    order: Optional[int] = Field(index=True)

    __table_args__ = (UniqueConstraint("parent_id", "child_id"),)

    # TBD: add the required relations: children, that cannot be standalone, but need a parent.
    relations: ClassVar = {
        # ResourceType.presentation: [ResourceType.quiz],
        ResourceType.presentation: [
            ResourceType.question,
            ResourceType.text,
            ResourceType.number,
            ResourceType.file,
        ],
        ResourceType.text: [
            ResourceType.text,
            ResourceType.link,
            ResourceType.number,
            ResourceType.file,
        ],
        ResourceType.number: [
            ResourceType.text,
            ResourceType.number,
            ResourceType.file,
        ],
        ResourceType.link: [ResourceType.file],
        ResourceType.file: [
            ResourceType.text,
            ResourceType.number,
            ResourceType.link,
            ResourceType.file,
        ],
        # ResourceType.quiz: [ResourceType.question],
        ResourceType.question: [ResourceType.message, ResourceType.numerical],
        ResourceType.demo_resource: [
            ResourceType.tag,
            ResourceType.demo_file,
        ],
        ResourceType.category: [
            ResourceType.demo_resource,
            ResourceType.protected_resource,
            ResourceType.public_resource,
        ],
        ResourceType.protected_resource: [
            ResourceType.protected_child,
            ResourceType.protected_grand_child,
        ],
        ResourceType.protected_child: [
            ResourceType.protected_grand_child,
        ],
    }


class ResourceHierarchyRead(BaseHierarchyCreate):
    """Read model for resource hierarchy"""

    order: Optional[int]


class ResourceHierarchyUpdate(BaseHierarchyUpdate):
    """Update model for resource hierarchy"""

    pass


class ResourceHierarchyMove(BaseModel):
    parent_id: uuid.UUID
    child_id: uuid.UUID
    position: Literal["before", "after", "start", "end"]
    other_child_id: uuid.UUID | None = None


class IdentityHierarchy(BaseHierarchyCreate, BaseHierarchy, table=True):
    """Table for identity hierarchy"""

    parent_id: uuid.UUID = Field(primary_key=True)
    child_id: uuid.UUID = Field(primary_key=True)

    __table_args__ = (UniqueConstraint("parent_id", "child_id"),)

    relations: ClassVar = {
        IdentityType.azure_group: [IdentityType.user],
        IdentityType.group: [IdentityType.group, IdentityType.user],
    }


class IdentityHierarchyRead(BaseHierarchyCreate):
    """Read model for identity hierarchy"""

    pass


class IdentityHierarchyUpdate(BaseHierarchyUpdate):
    """Update model for identity hierarchy"""

    pass


# endregion hierarchies
