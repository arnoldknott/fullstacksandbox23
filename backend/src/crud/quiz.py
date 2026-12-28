from models.quiz import (  # Quiz, QuizCreate, QuizRead, QuizUpdate,
    Message,
    MessageCreate,
    MessageRead,
    MessageUpdate,
    Numerical,
    NumericalCreate,
    NumericalRead,
    NumericalUpdate,
    Question,
    QuestionCreate,
    QuestionRead,
    QuestionUpdate,
)

from .base import BaseCRUD

# class QuizCRUD(
#     BaseCRUD[
#         Quiz,
#         QuizCreate,
#         QuizRead,
#         QuizUpdate,
#     ]
# ):
#     def __init__(self):
#         super().__init__(Quiz)


class QuestionCRUD(
    BaseCRUD[
        Question,
        QuestionCreate,
        QuestionRead,
        QuestionUpdate,
    ]
):
    def __init__(self):
        super().__init__(Question, allow_public_create=True)


class MessageCRUD(
    BaseCRUD[
        Message,
        MessageCreate,
        MessageRead,
        MessageUpdate,
    ]
):
    def __init__(self):
        super().__init__(Message, allow_public_create=True)


class NumericalCRUD(
    BaseCRUD[
        Numerical,
        NumericalCreate,
        NumericalRead,
        NumericalUpdate,
    ]
):
    def __init__(self):
        super().__init__(Numerical, allow_public_create=True)
