from typing import Annotated, Optional

from pydantic import AfterValidator, AnyUrl, FiniteFloat
from pydantic_extra_types.language_code import LanguageAlpha2

from core.types import KebabCase, ResourceType
from models.base import Attribute, Relationship, RelationshipHierarchyType, create_model

Text = create_model(
    name="Text",
    attributes=[
        Attribute(name="content", type=str),
        Attribute(name="category", type=Optional[KebabCase]),
        Attribute(name="language", type=Optional[LanguageAlpha2]),
        Attribute(name="confidential", type=Optional[str], encrypt=True),
    ],
    relationships=[
        Relationship(
            name="presentations",
            related_entity=ResourceType.presentation,
            hierarchy_type=RelationshipHierarchyType.child,
            back_populates="text_children",
        ),
        Relationship(
            name="text_parents",
            related_entity=ResourceType.text,
            hierarchy_type=RelationshipHierarchyType.child,
            back_populates="text_children",
        ),
        Relationship(
            name="number_parents",
            related_entity=ResourceType.number,
            hierarchy_type=RelationshipHierarchyType.child,
            back_populates="text_children",
        ),
        Relationship(
            name="text_children",
            related_entity=ResourceType.text,
            hierarchy_type=RelationshipHierarchyType.parent,
            back_populates="text_parents",
        ),
        Relationship(
            name="link_children",
            related_entity=ResourceType.link,
            hierarchy_type=RelationshipHierarchyType.parent,
            back_populates="text_parents",
        ),
        Relationship(
            name="number_children",
            related_entity=ResourceType.number,
            hierarchy_type=RelationshipHierarchyType.parent,
            back_populates="text_parents",
        ),
    ],
)


def validate_any_url(value: str) -> str:
    AnyUrl(value)
    return value


Link = create_model(
    name="Link",
    attributes=[
        Attribute(name="url", type=Annotated[str, AfterValidator(validate_any_url)]),
    ],
    relationships=[
        Relationship(
            name="text_parents",
            related_entity=ResourceType.text,
            hierarchy_type=RelationshipHierarchyType.child,
            back_populates="link_children",
        ),
    ],
)

Number = create_model(
    name="Number",
    attributes=[
        Attribute(name="value", type=FiniteFloat),
        Attribute(name="category", type=Optional[KebabCase]),
    ],
    relationships=[
        Relationship(
            name="presentations",
            related_entity=ResourceType.presentation,
            hierarchy_type=RelationshipHierarchyType.child,
            back_populates="number_children",
        ),
        Relationship(
            name="text_parents",
            related_entity=ResourceType.text,
            hierarchy_type=RelationshipHierarchyType.child,
            back_populates="number_children",
        ),
        Relationship(
            name="number_parents",
            related_entity=ResourceType.number,
            hierarchy_type=RelationshipHierarchyType.child,
            back_populates="number_children",
        ),
        Relationship(
            name="text_children",
            related_entity=ResourceType.text,
            hierarchy_type=RelationshipHierarchyType.parent,
            back_populates="number_parents",
        ),
        Relationship(
            name="number_children",
            related_entity=ResourceType.number,
            hierarchy_type=RelationshipHierarchyType.parent,
            back_populates="number_parents",
        ),
    ],
)


class TextCreate(Text.Create):
    model_config = Text.Create.model_config.copy()
    model_config["extra"] = "forbid"


class TextUpdate(Text.Update):
    model_config = Text.Update.model_config.copy()
    model_config["extra"] = "forbid"


class LinkCreate(Link.Create):
    model_config = Link.Create.model_config.copy()
    model_config["extra"] = "forbid"


class LinkUpdate(Link.Update):
    model_config = Link.Update.model_config.copy()
    model_config["extra"] = "forbid"


class NumberCreate(Number.Create):
    model_config = Number.Create.model_config.copy()
    model_config["extra"] = "forbid"


class NumberUpdate(Number.Update):
    model_config = Number.Update.model_config.copy()
    model_config["extra"] = "forbid"


Text.Create, Text.Update = TextCreate, TextUpdate
TextRead, TextExtended = Text.Read, Text.Extended
Link.Create, Link.Update = LinkCreate, LinkUpdate
LinkRead, LinkExtended = Link.Read, Link.Extended
Number.Create, Number.Update = NumberCreate, NumberUpdate
NumberRead, NumberExtended = Number.Read, Number.Extended
