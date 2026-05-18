# Ippolit - Personal Daily Data Tracking System

A Python-based personal data tracking application with database storage and Python Shiny integration capabilities. Track three types of daily data: scalar values (weight), multi-valued arrays (caffeine consumption), and boolean tasks (dishes completed).

## Features

- **Three Data Types Support**:
  - **Scalar**: Single values per day (e.g., weight, sleep hours)
  - **Array**: Multiple values per day (e.g., caffeine doses, meals)
  - **Boolean**: Task completion per day (e.g., exercise, dishes)

- **FastAPI Backend**: Modern REST API with automatic documentation
- **SQLite Database**: Simple file-based storage with migration support
- **Python Shiny Integration**: Optimized data export for dashboard creation
- **Daily Layout Management**: Automatic empty entry creation and templates
- **Data Export**: Pandas-compatible formats (tidy/long and wide formats)

## Quick Start

### 1. Installation

```bash
# Clone the repository
git clone <your-repo-url>
cd ippolit

# Create virtual environment with uv
uv venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install in development mode
uv pip install -e .
```

### 2. Database Setup

```bash
# Run database migrations
alembic upgrade head

# Set up default data types
python -c "
from ippolit.services import DailyLayoutService
from ippolit.database import get_db
db = next(get_db())
service = DailyLayoutService(db)
service.setup_default_data_types()
print('Default data types created!')
"
```

### 3. Start the API Server

```bash
# Start the FastAPI server
python -m ippolit.api

# Or use uvicorn directly
uvicorn ippolit.api.app:app --reload
```

The API will be available at:
- **API Docs**: http://localhost:8008/docs
- **ReDoc**: http://localhost:8008/redoc
- **Health Check**: http://localhost:8008/health

### 4. Test the API

```bash
# Run the demo client
python examples/api_client_demo.py
```

## Project Structure

```
ippolit/
├── src/ippolit/           # Main package
│   ├── api/               # FastAPI application
│   │   ├── routes/        # API route handlers
│   │   ├── dependencies.py # Dependency injection
│   │   └── app.py         # Main FastAPI app
│   ├── models/            # SQLAlchemy ORM models
│   ├── schemas/           # Pydantic validation schemas
│   ├── services/          # Business logic layer
│   ├── database/          # Database connection & migrations
│   ├── utils/            # Utility functions
│   └── config.py         # Configuration management
├── migrations/           # Alembic database migrations
├── examples/            # Example usage scripts
└── tests/              # Test suite
```

## Usage Examples

### Basic Data Entry

```python
from datetime import date
from examples.api_client_demo import IppolitClient

client = IppolitClient()

# Add scalar data
client.add_scalar_entry("weight", date.today(), 72.5)

# Add array data  
client.add_array_entry("caffeine", date.today(), [50, 50, 100])

# Add task completion
client.add_task_entry("dishes", date.today(), True)
```

### Data Export for Python Shiny

```python
import pandas as pd

# Export in tidy format (good for plotting)
tidy_df = client.export_pandas_data(
    start_date=date(2025, 1, 1),
    end_date=date(2025, 1, 7),
    format="tidy"
)

# Export in wide format (good for tables)
wide_df = client.export_pandas_data(
    start_date=date(2025, 1, 1), 
    end_date=date(2025, 1, 7),
    format="wide"
)

# Get summary statistics
stats = client.get_summary_statistics(
    start_date=date(2025, 1, 1),
    end_date=date(2025, 1, 7)
)
```

## API Endpoints

### Data Types
- `POST /api/v1/data-types/` - Create new data type
- `GET /api/v1/data-types/` - List all data types
- `GET /api/v1/data-types/{id}` - Get specific data type

### Data Entries
- `POST /api/v1/entries/scalar/{data_type_id}/{date}` - Add/update scalar entry
- `POST /api/v1/entries/array/{data_type_id}/{date}` - Add/update array entry
- `POST /api/v1/entries/task/{data_type_id}/{date}` - Add/update task entry
- `GET /api/v1/entries/{type}/{data_type_id}/{date}` - Get specific entry
- `GET /api/v1/entries/{type}/{data_type_id}/range` - Get entries for date range

### Daily Views
- `GET /api/v1/daily/{date}/summary` - Get complete daily summary
- `POST /api/v1/daily/{date}/layout` - Create daily layout
- `POST /api/v1/daily/setup/defaults` - Set up default data types

### Python Shiny Export
- `GET /api/v1/export/pandas/{start_date}/{end_date}` - Export pandas-compatible data
- `GET /api/v1/export/summary-stats/{start_date}/{end_date}` - Get summary statistics
- `GET /api/v1/export/variable/{name}/{start_date}/{end_date}` - Export single variable

## Default Data Types

The system comes with these default trackable data types:

| Name | Type | Unit | Description |
|------|------|------|-------------|
| weight | scalar | kg | Daily body weight |
| caffeine | array | mg | Caffeine consumption throughout the day |
| dishes | boolean | - | Did dishes |
| exercise | boolean | - | Exercised today |
| sleep_hours | scalar | hours | Hours of sleep |
| water_intake | scalar | liters | Water intake |

## Python Shiny Integration

The API is optimized for Python Shiny dashboards:

```python
# Example Shiny app structure
from shiny import App, ui, render
import pandas as pd
from examples.api_client_demo import IppolitClient

client = IppolitClient()

def server(input, output, session):
    @output
    @render.plot
    def weight_chart():
        # Get weight data
        df = client.export_variable_data("weight", start_date, end_date)
        # Create plot with matplotlib/plotly
        return create_weight_plot(df)
    
    @output 
    @render.table
    def daily_summary():
        # Get daily summaries
        df = client.export_pandas_data(start_date, end_date, format="wide")
        return df

app = App(ui.page(...), server)
```

## Configuration

Set environment variables to customize behavior:

```bash
# Database
export IPPOLIT_DB_URL="sqlite:///./my_data.db"
export IPPOLIT_DB_ECHO="false"

# API Server
export IPPOLIT_API_HOST="0.0.0.0"
export IPPOLIT_API_PORT="8080"
export IPPOLIT_API_DEBUG="false"

# Application
export IPPOLIT_DATA_DIR="/path/to/data"
export IPPOLIT_LOG_LEVEL="INFO"
```

## Development

### Running Tests

```bash
# Install dev dependencies
uv pip install -e .[dev]

# Run tests
pytest

# Run with coverage
pytest --cov=src/ippolit
```

### Database Migrations

```bash
# Create new migration
alembic revision --autogenerate -m "Description"

# Apply migrations
alembic upgrade head

# Rollback migration  
alembic downgrade -1
```

### Code Quality

```bash
# Format code
black src/ tests/

# Lint code
ruff src/ tests/

# Type checking
mypy src/
```

## License

MIT License - see LICENSE file for details.

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests
5. Run the test suite
6. Submit a pull request