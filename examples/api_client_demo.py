"""Example script showing how to interact with the Ippolit API from Python.

This demonstrates the integration patterns for Python Shiny applications.
"""

import requests
import pandas as pd
from datetime import date, timedelta
from typing import Dict, Any, Optional
import json


class IppolitClient:
    """Client for interacting with the Ippolit API."""
    
    def __init__(self, base_url: str = "http://localhost:8008/api/v1"):
        """Initialize the client with the API base URL."""
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
    
    def setup_defaults(self) -> Dict[str, Any]:
        """Set up default data types."""
        response = self.session.post(f"{self.base_url}/daily/setup/defaults")
        response.raise_for_status()
        return response.json()
    
    def create_daily_layout(self, target_date: date) -> Dict[str, Any]:
        """Create daily layout for a specific date."""
        response = self.session.post(f"{self.base_url}/daily/{target_date.isoformat()}/layout")
        response.raise_for_status()
        return response.json()
    
    def add_scalar_entry(self, data_type_name: str, date: date, value: Optional[float]) -> Dict[str, Any]:
        """Add a scalar entry."""
        # First get the data type ID
        data_type = self.get_data_type_by_name(data_type_name)
        if not data_type:
            raise ValueError(f"Data type '{data_type_name}' not found")
        
        data_type_id = data_type["id"]
        response = self.session.post(
            f"{self.base_url}/entries/scalar/{data_type_id}/{date.isoformat()}",
            json={"value": value}
        )
        response.raise_for_status()
        return response.json()
    
    def add_array_entry(self, data_type_name: str, date: date, values: list[float]) -> Dict[str, Any]:
        """Add an array entry."""
        # First get the data type ID
        data_type = self.get_data_type_by_name(data_type_name)
        if not data_type:
            raise ValueError(f"Data type '{data_type_name}' not found")
        
        data_type_id = data_type["id"]
        response = self.session.post(
            f"{self.base_url}/entries/array/{data_type_id}/{date.isoformat()}",
            json={"values": values}
        )
        response.raise_for_status()
        return response.json()
    
    def add_task_entry(self, data_type_name: str, date: date, completed: bool) -> Dict[str, Any]:
        """Add a task entry."""
        # First get the data type ID
        data_type = self.get_data_type_by_name(data_type_name)
        if not data_type:
            raise ValueError(f"Data type '{data_type_name}' not found")
        
        data_type_id = data_type["id"]
        response = self.session.post(
            f"{self.base_url}/entries/task/{data_type_id}/{date.isoformat()}",
            json={"completed": completed}
        )
        response.raise_for_status()
        return response.json()
    
    def get_data_type_by_name(self, name: str) -> Optional[Dict[str, Any]]:
        """Get data type by name."""
        try:
            response = self.session.get(f"{self.base_url}/data-types/by-name/{name}")
            response.raise_for_status()
            return response.json()
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 404:
                return None
            raise
    
    def get_daily_summary(self, target_date: date) -> Dict[str, Any]:
        """Get daily summary for a specific date."""
        response = self.session.get(f"{self.base_url}/daily/{target_date.isoformat()}/summary")
        response.raise_for_status()
        return response.json()
    
    def export_pandas_data(
        self, 
        start_date: date, 
        end_date: date, 
        format: str = "tidy",
        include_metadata: bool = True
    ) -> pd.DataFrame:
        """
        Export data as pandas DataFrame for Python Shiny.
        
        Args:
            start_date: Start date (inclusive)
            end_date: End date (inclusive)
            format: "tidy" (long) or "wide" format
            include_metadata: Include metadata columns
        
        Returns:
            pandas DataFrame with the exported data
        """
        response = self.session.get(
            f"{self.base_url}/export/pandas/{start_date.isoformat()}/{end_date.isoformat()}",
            params={
                "format": format,
                "include_metadata": include_metadata
            }
        )
        response.raise_for_status()
        
        data = response.json()
        return pd.DataFrame(data["data"])
    
    def get_summary_statistics(self, start_date: date, end_date: date) -> Dict[str, Any]:
        """Get summary statistics for all variables."""
        response = self.session.get(
            f"{self.base_url}/export/summary-stats/{start_date.isoformat()}/{end_date.isoformat()}"
        )
        response.raise_for_status()
        return response.json()
    
    def export_variable_data(
        self, 
        variable_name: str, 
        start_date: date, 
        end_date: date,
        format: str = "tidy"
    ) -> pd.DataFrame:
        """Export data for a single variable."""
        response = self.session.get(
            f"{self.base_url}/export/variable/{variable_name}/{start_date.isoformat()}/{end_date.isoformat()}",
            params={"format": format}
        )
        response.raise_for_status()
        
        data = response.json()
        return pd.DataFrame(data["data"])


def demo_usage():
    """Demonstration of how to use the Ippolit API client."""
    
    print("=== Ippolit API Client Demo ===")
    
    # Initialize client
    client = IppolitClient()
    
    try:
        # 1. Set up default data types
        print("\n1. Setting up default data types...")
        setup_result = client.setup_defaults()
        print(f"   Created {setup_result['total_created']} data types")
        
        # 2. Create layouts for the past week
        print("\n2. Creating daily layouts for the past week...")
        today = date.today()
        start_date = today - timedelta(days=6)
        
        for i in range(7):
            target_date = start_date + timedelta(days=i)
            client.create_daily_layout(target_date)
        print(f"   Created layouts for {start_date} to {today}")
        
        # 3. Add some sample data
        print("\n3. Adding sample data...")
        
        # Add weight data
        weights = [72.5, 72.3, 72.7, 72.1, 72.8, 72.4, 72.6]
        for i, weight in enumerate(weights):
            target_date = start_date + timedelta(days=i)
            client.add_scalar_entry("weight", target_date, weight)
        print("   Added weight data")
        
        # Add caffeine data (arrays)
        caffeine_data = [
            [50, 50],      # Mon: 2 x 50mg
            [100],         # Tue: 1 x 100mg  
            [50, 50, 50],  # Wed: 3 x 50mg
            [],            # Thu: no caffeine
            [100, 50],     # Fri: 100mg + 50mg
            [50],          # Sat: 1 x 50mg
            []             # Sun: no caffeine
        ]
        for i, values in enumerate(caffeine_data):
            target_date = start_date + timedelta(days=i)
            if values:  # Only add if there are values
                client.add_array_entry("caffeine", target_date, values)
        print("   Added caffeine data")
        
        # Add task completion data
        dishes_completed = [True, True, False, True, True, False, True]
        exercise_completed = [False, True, True, False, True, True, False]
        
        for i, (dishes, exercise) in enumerate(zip(dishes_completed, exercise_completed)):
            target_date = start_date + timedelta(days=i)
            client.add_task_entry("dishes", target_date, dishes)
            client.add_task_entry("exercise", target_date, exercise)
        print("   Added task completion data")
        
        # 4. Export data for Python Shiny
        print("\n4. Exporting data for Python Shiny...")
        
        # Tidy format (good for ggplot-style plotting)
        tidy_df = client.export_pandas_data(start_date, today, format="tidy")
        print(f"   Tidy format: {len(tidy_df)} rows x {len(tidy_df.columns)} columns")
        print("   Columns:", list(tidy_df.columns))
        
        # Wide format (good for tabular display)
        wide_df = client.export_pandas_data(start_date, today, format="wide")
        print(f"   Wide format: {len(wide_df)} rows x {len(wide_df.columns)} columns")
        
        # 5. Get summary statistics
        print("\n5. Getting summary statistics...")
        stats = client.get_summary_statistics(start_date, today)
        print("   Variables with stats:")
        for var_name, var_stats in stats["variables"].items():
            if var_stats["type"] == "scalar" and "mean" in var_stats:
                print(f"     {var_name}: mean={var_stats['mean']}, fill_rate={var_stats['fill_rate']}")
            elif var_stats["type"] == "boolean":
                print(f"     {var_name}: completion_rate={var_stats['completion_rate']}")
        
        # 6. Export specific variable
        print("\n6. Exporting weight data specifically...")
        weight_df = client.export_variable_data("weight", start_date, today)
        print(f"   Weight data: {len(weight_df)} rows")
        print("   Sample values:", weight_df["value"].dropna().tolist()[:3])
        
        print("\n=== Demo completed successfully! ===")
        print("\nThis data can now be used in Python Shiny for:")
        print("- Interactive charts and visualizations")
        print("- Data input forms")
        print("- Statistical summaries and trends")
        print("- Personalized dashboards")
        
    except requests.exceptions.RequestException as e:
        print(f"\nError: Could not connect to API. Is the server running?")
        print(f"Expected URL: http://localhost:8008")
        print(f"Error details: {e}")
    except Exception as e:
        print(f"\nUnexpected error: {e}")


if __name__ == "__main__":
    demo_usage()