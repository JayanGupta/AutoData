"""Versioned cleaning metadata; no data samples or executable code are stored."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import inspect
import json

import pandas as pd

from .cleaning import OPERATIONS, _coerce_numeric, review_clean


def transformation_record(action, params, before, after, description,
                          input_revision, output_revision, duration_ms):
    bound = inspect.signature(OPERATIONS[action]).bind(before, **params)
    bound.apply_defaults()
    parameters = {k: v for k, v in bound.arguments.items() if k != 'df'}
    # Detach mutable caller-owned lists and enforce portable JSON metadata.
    parameters = json.loads(json.dumps(parameters, allow_nan=False))
    resolved = {}
    if action == 'fill_missing_numeric':
        value = parameters['value']
        numbers = _coerce_numeric(before[parameters['column']])
        resolved['fill_values'] = {parameters['column']: float(
            numbers.mean() if value == 'mean' else numbers.median() if value == 'median' else value)}
    elif action in ('fill_all_numeric_median', 'fill_all_numeric_zero'):
        resolved['fill_values'] = {
            col: float(before[col].median()) if action.endswith('median') else 0
            for col in before.columns
            if pd.api.types.is_numeric_dtype(before[col]) and before[col].isna().any()
            and (not action.endswith('median') or pd.notna(before[col].median()))
        }
    elif action == 'fill_missing':
        blanks = before[parameters['column']].isna() | before[parameters['column']].map(
            lambda value: isinstance(value, str) and not value.strip())
        if blanks.any():
            value = after.loc[blanks, parameters['column']].iloc[0]
            resolved['fill_values'] = {parameters['column']: value.item() if hasattr(value, 'item') else value}
    review = review_clean(before, after, description, action, parameters)
    summary = {k: deepcopy(v) for k, v in review.items() if k not in ('examples', 'description')}
    record = {
        'schema_version': 1, 'operation_version': 1, 'operation': action,
        'parameters': parameters, 'resolved_parameters': resolved,
        'input_revision': input_revision, 'output_revision': output_revision,
        'applied_at': datetime.now(timezone.utc).isoformat(),
        'duration_ms': round(duration_ms, 3), 'summary': summary,
    }
    return json.loads(json.dumps(record, allow_nan=False))
