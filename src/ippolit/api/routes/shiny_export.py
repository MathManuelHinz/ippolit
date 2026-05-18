"""API routes for Python Shiny data export."""

from typing import List, Optional, Any, Dict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status, Query
import pandas as pd

from ...services import DailyLayoutService, EntryService
from ...models import DataKind
from ...api.dependencies import get_daily_layout_service, get_entry_service
from ...utils.dates import get_date_range

router = APIRouter(prefix="/export", tags=["Python Shiny Export"])


@router.get("/pandas/{start_date}/{end_date}")
async def export_for_pandas(
    start_date: date,
    end_date: date,
    format: str = Query("tidy", description="Export format: 'tidy' (long) or 'wide'"),
    include_metadata: bool = Query(True, description="Include metadata columns"),
    layout_service: DailyLayoutService = Depends(get_daily_layout_service),
    entry_service: EntryService = Depends(get_entry_service)
) -> Dict[str, Any]:
    """
    Export all data in a pandas-compatible format for Python Shiny.
    
    Returns data in either 'tidy' (long) or 'wide' format.
    Tidy format: Each row is one observation (date, variable, value)
    Wide format: Each row is one date with columns for each variable
    """
    try:
        if start_date > end_date:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="start_date must be <= end_date"
            )
        
        # Limit range to prevent performance issues
        date_diff = (end_date - start_date).days
        if date_diff > 365:  # Max 1 year
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Date range cannot exceed 365 days"
            )
        
        # Get all data types
        data_types = entry_service.list_data_types()
        dates = get_date_range(start_date, end_date)
        
        if format == "tidy":
            # Tidy/long format - each row is one observation
            tidy_data = []
            
            for target_date in dates:
                summary = layout_service.get_daily_summary(target_date)
                
                # Scalar values
                for var_name, var_data in summary["scalars"].items():
                    row = {
                        "date": target_date.isoformat(),
                        "variable": var_name,
                        "type": "scalar",
                        "value": var_data["value"],
                        "filled": var_data["filled"],
                    }
                    if include_metadata:
                        row.update({
                            "unit": var_data["unit"],
                            "weekday": target_date.weekday(),
                            "is_weekend": target_date.weekday() >= 5
                        })
                    tidy_data.append(row)
                
                # Array values (expand each element)
                for var_name, var_data in summary["arrays"].items():
                    if var_data["filled"] and var_data["values"]:
                        for idx, value in enumerate(var_data["values"]):
                            row = {
                                "date": target_date.isoformat(),
                                "variable": var_name,
                                "type": "array",
                                "value": value,
                                "filled": True,
                                "array_index": idx,
                                "array_total": var_data["count"]
                            }
                            if include_metadata:
                                row.update({
                                    "unit": var_data["unit"],
                                    "weekday": target_date.weekday(),
                                    "is_weekend": target_date.weekday() >= 5
                                })
                            tidy_data.append(row)
                    else:
                        # Empty array entry
                        row = {
                            "date": target_date.isoformat(),
                            "variable": var_name,
                            "type": "array",
                            "value": None,
                            "filled": False,
                            "array_index": None,
                            "array_total": 0
                        }
                        if include_metadata:
                            row.update({
                                "unit": var_data["unit"],
                                "weekday": target_date.weekday(),
                                "is_weekend": target_date.weekday() >= 5
                            })
                        tidy_data.append(row)
                
                # Task values
                for var_name, var_data in summary["tasks"].items():
                    row = {
                        "date": target_date.isoformat(),
                        "variable": var_name,
                        "type": "boolean",
                        "value": var_data["completed"],
                        "filled": var_data["exists"]
                    }
                    if include_metadata:
                        row.update({
                            "unit": None,
                            "weekday": target_date.weekday(),
                            "is_weekend": target_date.weekday() >= 5
                        })
                    tidy_data.append(row)
            
            return {
                "format": "tidy",
                "data": tidy_data,
                "total_rows": len(tidy_data),
                "date_range": {
                    "start": start_date.isoformat(),
                    "end": end_date.isoformat(),
                    "days": len(dates)
                },
                "variables": [dt.name for dt in data_types]
            }
        
        elif format == "wide":
            # Wide format - each row is one date with columns for each variable
            wide_data = []
            
            for target_date in dates:
                summary = layout_service.get_daily_summary(target_date)
                
                row = {"date": target_date.isoformat()}
                
                if include_metadata:
                    row.update({
                        "weekday": target_date.weekday(),
                        "is_weekend": target_date.weekday() >= 5
                    })
                
                # Add scalar columns
                for var_name, var_data in summary["scalars"].items():
                    row[f"{var_name}"] = var_data["value"]
                    if include_metadata:
                        row[f"{var_name}_filled"] = var_data["filled"]
                        row[f"{var_name}_unit"] = var_data["unit"]
                
                # Add array columns (as JSON strings for pandas compatibility)
                for var_name, var_data in summary["arrays"].items():
                    row[f"{var_name}"] = var_data["values"] if var_data["filled"] else None
                    row[f"{var_name}_count"] = var_data["count"]
                    if include_metadata:
                        row[f"{var_name}_filled"] = var_data["filled"]
                        row[f"{var_name}_unit"] = var_data["unit"]
                
                # Add task columns
                for var_name, var_data in summary["tasks"].items():
                    row[f"{var_name}"] = var_data["completed"]
                    if include_metadata:
                        row[f"{var_name}_exists"] = var_data["exists"]
                
                wide_data.append(row)
            
            return {
                "format": "wide",
                "data": wide_data,
                "total_rows": len(wide_data),
                "date_range": {
                    "start": start_date.isoformat(),
                    "end": end_date.isoformat(),
                    "days": len(dates)
                },
                "columns": list(wide_data[0].keys()) if wide_data else []
            }
        
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="format must be 'tidy' or 'wide'"
            )
            
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to export data: {str(e)}"
        )


@router.get("/summary-stats/{start_date}/{end_date}")
async def export_summary_statistics(
    start_date: date,
    end_date: date,
    layout_service: DailyLayoutService = Depends(get_daily_layout_service),
    entry_service: EntryService = Depends(get_entry_service)
) -> Dict[str, Any]:
    """
    Export aggregated statistics for data visualization in Python Shiny.
    
    Returns summary statistics for each variable over the date range.
    """
    try:
        if start_date > end_date:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="start_date must be <= end_date"
            )
        
        # Get all data types
        data_types = entry_service.list_data_types()
        dates = get_date_range(start_date, end_date)
        
        stats_summary = {
            "date_range": {
                "start": start_date.isoformat(),
                "end": end_date.isoformat(),
                "days": len(dates)
            },
            "variables": {}
        }
        
        for data_type in data_types:
            var_name = data_type.name
            var_stats = {
                "name": var_name,
                "type": data_type.data_kind.value,
                "unit": data_type.unit,
                "description": data_type.description
            }
            
            if data_type.data_kind == DataKind.SCALAR:
                # Scalar statistics
                values = []
                filled_count = 0
                
                for target_date in dates:
                    summary = layout_service.get_daily_summary(target_date)
                    scalar_data = summary["scalars"].get(var_name)
                    if scalar_data and scalar_data["filled"] and scalar_data["value"] is not None:
                        values.append(float(scalar_data["value"]))
                        filled_count += 1
                
                if values:
                    var_stats.update({
                        "count": len(values),
                        "filled_days": filled_count,
                        "missing_days": len(dates) - filled_count,
                        "fill_rate": round(filled_count / len(dates), 3),
                        "mean": round(sum(values) / len(values), 3),
                        "min": min(values),
                        "max": max(values),
                        "latest_value": values[-1] if values else None
                    })
                else:
                    var_stats.update({
                        "count": 0,
                        "filled_days": 0,
                        "missing_days": len(dates),
                        "fill_rate": 0.0
                    })
            
            elif data_type.data_kind == DataKind.ARRAY:
                # Array statistics
                all_values = []
                filled_count = 0
                total_entries = 0
                
                for target_date in dates:
                    summary = layout_service.get_daily_summary(target_date)
                    array_data = summary["arrays"].get(var_name)
                    if array_data and array_data["filled"] and array_data["values"]:
                        all_values.extend([float(v) for v in array_data["values"]])
                        filled_count += 1
                        total_entries += array_data["count"]
                
                var_stats.update({
                    "filled_days": filled_count,
                    "missing_days": len(dates) - filled_count,
                    "fill_rate": round(filled_count / len(dates), 3),
                    "total_entries": total_entries,
                    "avg_entries_per_day": round(total_entries / max(filled_count, 1), 2)
                })
                
                if all_values:
                    var_stats.update({
                        "total_values": len(all_values),
                        "mean_value": round(sum(all_values) / len(all_values), 3),
                        "min_value": min(all_values),
                        "max_value": max(all_values)
                    })
            
            elif data_type.data_kind == DataKind.BOOLEAN:
                # Task statistics
                completed_count = 0
                existing_count = 0
                
                for target_date in dates:
                    summary = layout_service.get_daily_summary(target_date)
                    task_data = summary["tasks"].get(var_name)
                    if task_data and task_data["exists"]:
                        existing_count += 1
                        if task_data["completed"]:
                            completed_count += 1
                
                var_stats.update({
                    "tracked_days": existing_count,
                    "untracked_days": len(dates) - existing_count,
                    "completion_count": completed_count,
                    "completion_rate": round(completed_count / max(existing_count, 1), 3),
                    "track_rate": round(existing_count / len(dates), 3)
                })
            
            stats_summary["variables"][var_name] = var_stats
        
        return stats_summary
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate summary statistics: {str(e)}"
        )


@router.get("/variable/{variable_name}/{start_date}/{end_date}")
async def export_single_variable(
    variable_name: str,
    start_date: date,
    end_date: date,
    format: str = Query("tidy", description="Export format: 'tidy' or 'wide'"),
    layout_service: DailyLayoutService = Depends(get_daily_layout_service),
    entry_service: EntryService = Depends(get_entry_service)
) -> Dict[str, Any]:
    """
    Export data for a single variable optimized for Python Shiny visualization.
    
    Useful for focused analysis or charts of specific metrics.
    """
    try:
        # Validate variable exists
        data_type = entry_service.get_data_type_by_name(variable_name)
        if not data_type:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Variable '{variable_name}' not found"
            )
        
        if start_date > end_date:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="start_date must be <= end_date"
            )
        
        dates = get_date_range(start_date, end_date)
        variable_data = []
        
        for target_date in dates:
            summary = layout_service.get_daily_summary(target_date)
            
            # Extract data based on variable type
            if data_type.data_kind == DataKind.SCALAR:
                scalar_data = summary["scalars"].get(variable_name, {})
                entry = {
                    "date": target_date.isoformat(),
                    "value": scalar_data.get("value"),
                    "filled": scalar_data.get("filled", False)
                }
            elif data_type.data_kind == DataKind.ARRAY:
                array_data = summary["arrays"].get(variable_name, {})
                if format == "tidy":
                    # Expand array entries
                    if array_data.get("filled") and array_data.get("values"):
                        for idx, value in enumerate(array_data["values"]):
                            variable_data.append({
                                "date": target_date.isoformat(),
                                "value": value,
                                "array_index": idx,
                                "array_total": array_data["count"],
                                "filled": True
                            })
                    else:
                        variable_data.append({
                            "date": target_date.isoformat(),
                            "value": None,
                            "array_index": None,
                            "array_total": 0,
                            "filled": False
                        })
                    continue  # Skip adding to variable_data again
                else:
                    # Wide format - keep as array
                    entry = {
                        "date": target_date.isoformat(),
                        "values": array_data.get("values", []),
                        "count": array_data.get("count", 0),
                        "filled": array_data.get("filled", False)
                    }
            else:  # Boolean
                task_data = summary["tasks"].get(variable_name, {})
                entry = {
                    "date": target_date.isoformat(),
                    "completed": task_data.get("completed", False),
                    "exists": task_data.get("exists", False)
                }
            
            if data_type.data_kind != DataKind.ARRAY or format != "tidy":
                variable_data.append(entry)
        
        return {
            "variable_name": variable_name,
            "variable_type": data_type.data_kind.value,
            "unit": data_type.unit,
            "description": data_type.description,
            "format": format,
            "data": variable_data,
            "total_rows": len(variable_data),
            "date_range": {
                "start": start_date.isoformat(),
                "end": end_date.isoformat(),
                "days": len(dates)
            }
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to export variable data: {str(e)}"
        )