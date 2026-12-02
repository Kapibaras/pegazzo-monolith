from fastapi import Depends, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel


def reject_unknown_query_params(schema: type[BaseModel]):
    """Return a dependency that answers 422 when the request has a query parameter the schema does not declare."""
    allowed = {field.alias or name for name, field in schema.model_fields.items()}

    def check(request: Request) -> None:
        unknown = sorted(set(request.query_params) - allowed)
        if unknown:
            raise RequestValidationError(
                [
                    {
                        "type": "extra_forbidden",
                        "loc": ("query", key),
                        "msg": "Extra inputs are not permitted",
                        "input": request.query_params[key],
                    }
                    for key in unknown
                ],
            )

    return Depends(check)
