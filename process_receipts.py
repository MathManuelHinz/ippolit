"""
Receipt Processing Script for Ippolit

Loads receipt CSV files from the receipts folder, computes daily Mio Mate Zero bottle count
and total price per day, and saves the price as scalar entries in the ippolit database.
The bottle count is only printed: the 'mio_mate' variable was removed on 2026-12-20 (Mio Mio
Mate Zero is logged as a drink in the Food tab now, which also counts its caffeine).
"""

from __future__ import annotations

import csv
import glob
import os
import sys
from datetime import datetime, date
from pathlib import Path
from typing import Dict, List, Union, Tuple, Any

# Ensure src is in python path to import ippolit modules
REPO_ROOT = Path(__file__).resolve().parent
SRC_PATH = REPO_ROOT / "src"
if str(SRC_PATH) not in sys.path:
    sys.path.insert(0, str(SRC_PATH))

from ippolit.database.connection import db_manager
from ippolit.services.entry_service import EntryService, ScalarEntryService
from ippolit.models.data_types import DataKind


ReceiptRow = Dict[str, Any]


def load_receipt_csvs(receipts_dir: Union[str, Path] = "receipts") -> List[ReceiptRow]:
    """
    Load all CSV files from the specified receipts directory.
    
    Args:
        receipts_dir: Path to directory containing receipt CSV files.
        
    Returns:
        List of dictionaries representing rows across all CSV files.
    """
    path = Path(receipts_dir)
    csv_files = sorted(path.glob("*.csv"))
    rows: List[ReceiptRow] = []
    
    for file_path in csv_files:
        with open(file_path, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                # Strip spaces from keys and values
                clean_row = {k.strip(): v.strip() for k, v in row.items() if k is not None}
                if not clean_row or not any(clean_row.values()):
                    continue
                
                rows.append({
                    "item_name": clean_row.get("item name", ""),
                    "quantity": float(clean_row.get("quantity", 0)),
                    "price": float(clean_row.get("price", 0.0)),
                    "date": clean_row.get("date", ""),
                    "source_file": file_path.name,
                })
                
    return rows


def mio_mate(rows: List[ReceiptRow]) -> Dict[date, int]:
    """
    Calculate the number of bottles of Mio Mio Mate Zero per day.
    
    Rule: One unit of Mio Mate Zero which costs 9.0 corresponds to 8 bottles.
          If a Mio Mate Zero item line has a unit price other than 9.0, raise ValueError.
          
    Args:
        rows: List of receipt row dictionaries.
        
    Returns:
        Dictionary mapping date -> total bottle count.
    """
    daily_bottles: Dict[date, int] = {}

    for row in rows:
        item_name = row.get("item_name", "").upper()
        if "MIO MATE" in item_name or "MIO MATE ZERO" in item_name:
            unit_price = row.get("price", 0.0)
            quantity = row.get("quantity", 1.0)
            
            # Unit price per crate of 8 bottles must be 9.0 EUR
            if abs(unit_price - 9.0) > 1e-6:
                raise ValueError(
                    f"Invalid Mio Mate Zero price encountered: price={unit_price}, quantity={quantity} "
                    f"in item '{row.get('item_name')}' (expected 9.0 EUR per unit of 8 bottles)."
                )
            
            bottles = int(quantity * 12)
            row_date = date.fromisoformat(row["date"])
            daily_bottles[row_date] = daily_bottles.get(row_date, 0) + bottles

    return daily_bottles


def price(rows: List[ReceiptRow]) -> Dict[date, float]:
    """
    Calculate the total receipt price per day.
    Each item line total is computed as quantity * unit_price.
    
    Args:
        rows: List of receipt row dictionaries.
        
    Returns:
        Dictionary mapping date -> total price rounded to 2 decimal places.
    """
    daily_price: Dict[date, float] = {}

    for row in rows:
        unit_price = row.get("price", 0.0)
        quantity = row.get("quantity", 1.0)
        line_total = quantity * unit_price

        row_date = date.fromisoformat(row["date"])
        daily_price[row_date] = daily_price.get(row_date, 0.0) + line_total

    return {d: round(total, 2) for d, total in daily_price.items()}


def import_receipts_to_db(receipts_dir: Union[str, Path] = "receipts") -> Tuple[Dict[date, int], Dict[date, float]]:
    """
    Loads receipt CSV files, calculates Mio Mate bottle counts and daily total prices,
    and saves them as scalar entries in the ippolit database.
    
    Args:
        receipts_dir: Path to directory containing receipt CSV files.
        
    Returns:
        Tuple of (daily_mio_mate_map, daily_price_map).
    """
    rows = load_receipt_csvs(receipts_dir)
    
    # Process calculations using the two functions
    mio_mate_by_date = mio_mate(rows)
    price_by_date = price(rows)

    # Get all distinct dates across both measurements
    all_dates = sorted(set(list(price_by_date.keys()) + list(mio_mate_by_date.keys())))

    session = db_manager.session_factory()
    try:
        entry_service = EntryService(session)
        scalar_service = ScalarEntryService(session)

        # 1. Ensure 'price' data type exists
        price_dt = entry_service.get_data_type_by_name("price")
        if not price_dt:
            print("Creating data type 'price'...")
            price_dt = entry_service.create_data_type(
                name="price",
                data_kind=DataKind.SCALAR,
                description="Daily total receipt expenditure",
                unit="EUR"
            )

        assert price_dt is not None

        # 2. Add or update scalar entries for each date
        for entry_date in all_dates:
            total_price = price_by_date.get(entry_date, 0.0)
            bottle_count = mio_mate_by_date.get(entry_date, 0)

            # Record total price
            scalar_service.create_or_update_entry(
                data_type_id=int(price_dt.id),
                date=entry_date,
                value=total_price
            )

            print(f"[{entry_date}] Price: {total_price:.2f} EUR -> saved to DB (Mio Mate Zero bought: {bottle_count} bottles, not saved).")

        session.commit()
    finally:
        session.close()

    return mio_mate_by_date, price_by_date


def main() -> None:
    print("=" * 60)
    print("Processing receipts from 'receipts/' folder...")
    print("=" * 60)
    
    receipts_dir = REPO_ROOT / "receipts"
    if not receipts_dir.exists():
        print(f"Error: Directory '{receipts_dir}' does not exist.")
        sys.exit(1)
        
    try:
        mio_mate_by_date, price_by_date = import_receipts_to_db(receipts_dir)
        print("\nSuccessfully processed all receipts and saved entries to ippolit database.")
    except Exception as e:
        print(f"\nError processing receipts: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
