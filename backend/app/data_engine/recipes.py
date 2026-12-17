"""Portable cleaning instructions. Only explicitly supported operations can run."""
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .cleaning import DATE_FORMATS, blank_cells, prepare_clean, review_clean

MAX_BYTES = 1024 * 1024
MAX_STEPS = 50
COLUMN_ONLY = {"trim_whitespace", "lowercase_column", "convert_numeric",
               "drop_column", "drop_missing_in_column"}
WITH_VALUE = {"rename_column", "fill_missing", "fill_missing_numeric", "keep_matching_rows"}
WHOLE_TABLE = {"trim_all_whitespace", "drop_missing_rows"}
GUARDED_REMOVALS = {"drop_empty_columns", "drop_constant_columns"}


def kind(series):
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_numeric_dtype(series):
        return "number"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "date"
    return "text"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Step(StrictModel):
    operation_version: int = Field(ge=1, le=1)
    operation: str
    parameters: dict[str, str | int | float | list[str] | None]
    requires: dict[str, Literal["number", "text", "boolean", "date"]]

    def columns(self):
        """None denotes a whole-table operation requiring an exact schema."""
        action, params = self.operation, self.parameters
        if action in GUARDED_REMOVALS:
            targets = params.get("columns")
            if (params.keys() == {"columns"} and isinstance(targets, list)
                    and targets and len(set(targets)) == len(targets)):
                return targets
            raise ValueError("Column removal requires a saved list of distinct column names.")
        if action == "standardize_dates":
            if (params.keys() == {"column", "date_format"} and isinstance(params["column"], str)
                    and isinstance(params["date_format"], str) and params["date_format"] in DATE_FORMATS):
                return [params["column"]]
            raise ValueError("Choose an explicit date format and recreate this step before saving.")
        if action in WHOLE_TABLE and not params:
            return None
        if action == "drop_duplicates" and params.keys() == {"columns", "keep"}:
            keys = params["columns"]
            if params["keep"] in ("first", "last"):
                if keys is None or (isinstance(keys, list) and keys and len(set(keys)) == len(keys)):
                    return keys
        if action in COLUMN_ONLY | WITH_VALUE:
            fields = {"column"}
            if action in WITH_VALUE:
                fields.add("value")
                value = params.get("value")
                if not isinstance(value, (str, float, int)):
                    raise ValueError("Expected a replacement or comparison value.")
                if action == "rename_column" and not isinstance(value, str):
                    raise ValueError("Expected a new column name.")
                if action == "fill_missing_numeric" and isinstance(value, str):
                    raise ValueError("Expected a saved numeric fill value.")
            if action == "keep_matching_rows":
                fields.add("operator")
                if not isinstance(params.get("operator"), str):
                    raise ValueError("Expected a filter condition.")
            if params.keys() == fields and isinstance(params["column"], str):
                return [params["column"]]
        raise ValueError(f"Unsupported operation or parameters for '{action}'. Use explicit column steps.")

    def check(self, df):
        columns = self.columns()
        if columns is None and set(df.columns) != self.requires.keys():
            raise ValueError("This whole-table step needs exactly the original column names.")
        if columns is not None and set(columns) != self.requires.keys():
            raise ValueError("Required columns do not match the operation.")
        for name, expected in self.requires.items():
            if name not in df:
                raise ValueError(f"Missing column '{name}'.")
            actual = kind(df[name])
            if actual != expected:
                raise ValueError(f"Column '{name}' needs {expected}, found {actual}.")


class Recipe(StrictModel):
    schema_version: int = Field(ge=1, le=1)
    steps: list[Step] = Field(min_length=1, max_length=MAX_STEPS)


def export_recipe(history):
    steps = []
    for i, entry in enumerate(history, 1):
        record = entry.get("transformation")
        if not record or record.get("schema_version") != 1 or record.get("operation_version") != 1:
            raise ValueError(f"Step {i} lacks compatible history. Recreate it on the original data.")
        action = record["operation"]
        params = record["parameters"].copy()
        if action in GUARDED_REMOVALS:
            # Older structured histories also recorded the exact columns in the review.
            targets = record.get("summary", {}).get("columns_removed")
            if not targets:
                raise ValueError(f"Step {i} has no recorded columns to remove.")
            params = {"columns": targets}
        fills = record["resolved_parameters"].get("fill_values", {})
        if action == "fill_missing_numeric":
            params["value"] = fills[params["column"]]
        instructions = [(action, params)]
        if action in ("fill_all_numeric_median", "fill_all_numeric_zero"):
            instructions = [("fill_missing_numeric", {"column": col, "value": val})
                            for col, val in fills.items()]
            if not instructions:
                raise ValueError(f"Step {i} has no saved fill values.")
        df = entry["engine"].df
        for name, parameters in instructions:
            try:
                step = Step(operation_version=1, operation=name, parameters=parameters, requires={})
                columns = step.columns()
                step.requires = {col: kind(df[col]) for col in (df.columns if columns is None else columns)}
            except ValueError as exc:
                raise ValueError(f"Step {i} cannot be saved. {exc}") from exc
            steps.append(step)
    if not 1 <= len(steps) <= MAX_STEPS:
        raise ValueError(f"Save between 1 and {MAX_STEPS} steps per recipe.")
    content = Recipe(schema_version=1, steps=steps).model_dump_json(indent=2)
    if len(content.encode()) > MAX_BYTES:
        raise ValueError("Recipe exceeds 1 MiB.")
    return content


def table_counts(df):
    return {"rows": len(df), "columns": len(df.columns),
            "blanks": sum(int(blank_cells(df[col]).sum()) for col in df.columns)}


def replay(content, engine, staged=None):
    if len(content.encode()) > MAX_BYTES:
        raise ValueError("Recipe exceeds 1 MiB.")
    try:
        recipe = Recipe.model_validate_json(content)
    except ValidationError as exc:
        problem = exc.errors(include_input=False)[0]
        location = problem["loc"]
        if len(location) >= 2 and location[0] == "steps" and isinstance(location[1], int):
            location = (f"Step {location[1] + 1}", *location[2:])
        path = ".".join(map(str, location)) or "file"
        raise ValueError(f"Invalid recipe at {path}. {problem['msg']}") from exc

    df = engine.df
    reviews = []
    for i, step in enumerate(recipe.steps, 1):
        try:
            step.check(df)
            if staged is not None:
                result, _ = staged.apply_clean(step.operation, step.parameters)
                df = result.df
            else:
                result, description = prepare_clean(df, step.operation, step.parameters)
                reviews.append(review_clean(df, result, description, step.operation, step.parameters))
                df = result.reset_index(drop=True)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Step {i} ({step.operation}) failed. {exc}") from exc
    if staged is None:
        # Measure the final table directly. Later steps can undo earlier edits.
        return {"reviews": reviews, "before": table_counts(engine.df), "after": table_counts(df)}
