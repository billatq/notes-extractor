#!/usr/bin/env python3
"""
PDF to Markdown Note Extraction Script

Converts handwritten notes from PDFs into a single markdown file.
"""

import argparse
import base64
import io
import json
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import requests
from pdf2image import convert_from_path
from PIL import Image
from dotenv import load_dotenv

from config import (
    LM_STUDIO_URL,
    IMAGE_DPI,
    OUTPUT_DIR,
    DEFAULT_MODEL,
    MAX_RETRIES,
    RETRY_DELAY,
    validate_config,
)


# Load environment variables
load_dotenv()

# Validate configuration
validate_config()


def convert_pdf_to_images(pdf_path: str, dpi: int = IMAGE_DPI) -> List[Image.Image]:
    """
    Convert PDF pages to images.

    Args:
        pdf_path: Path to the PDF file
        dpi: DPI for image conversion

    Returns:
        List of PIL Image objects

    Raises:
        FileNotFoundError: If PDF file doesn't exist
        Exception: If PDF conversion fails
    """
    pdf_path = Path(pdf_path)

    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    # Create a temp directory in the output directory for PDF conversion
    output_dir = Path(OUTPUT_DIR)
    temp_dir = output_dir / "temp_pdf_conversion"
    temp_dir.mkdir(parents=True, exist_ok=True)

    try:
        # Convert PDF to images, storing them in our temp directory
        images = convert_from_path(str(pdf_path), dpi=dpi, output_folder=str(temp_dir))
        print(f"Converted {len(images)} pages from PDF")

        # Load images from temp directory (pdf2image creates PPM files by default)
        image_files = sorted(temp_dir.glob("*.ppm"))
        images = [Image.open(img) for img in image_files]

        # Debug: print image info
        for i, img in enumerate(images, 1):
            print(f"  Image {i}: size={img.size}, mode={img.mode}")

        return images
    except Exception as e:
        raise Exception(f"Failed to convert PDF: {str(e)}")
    finally:
        # Clean up temp directory after processing
        if temp_dir.exists():
            shutil.rmtree(temp_dir)
            print(f"Cleaned up temp directory: {temp_dir}")


def image_to_base64(image: Image.Image) -> str:
    """
    Convert PIL Image to base64 string.

    Args:
        image: PIL Image object

    Returns:
        Base64 encoded string
    """
    buffered = io.BytesIO()
    image.save(buffered, format="PNG")
    return base64.b64encode(buffered.getvalue()).decode("utf-8")


def send_to_lm_studio(image: Image.Image, model: str = DEFAULT_MODEL) -> str:
    """
    Send image to LM Studio for OCR.

    Args:
        image: PIL Image object
        model: Model name to use

    Returns:
        OCR text response from LM Studio

    Raises:
        Exception: If LM Studio request fails
    """
    base64_image = image_to_base64(image)

    headers = {
        "Content-Type": "application/json",
    }

    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "Extract all text from this image. Return the text exactly as it appears, preserving line breaks and formatting. Do not add any additional text, headers, or metadata. IMPORTANT: Do not include text that appears to be scratched through, crossed out, or deleted. Only include text that is clearly visible and not marked for deletion.",
                    },
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/png;base64,{base64_image}"
                        },
                    },
                ],
            }
        ],
        "max_tokens": 10000,
    }

    for attempt in range(MAX_RETRIES):
        try:
            print(f"  Sending request to LM Studio (attempt {attempt + 1}/{MAX_RETRIES})...")
            response = requests.post(
                LM_STUDIO_URL,
                headers=headers,
                json=payload,
                timeout=60,
            )
            print(f"  Response status: {response.status_code}")

            if response.status_code != 200:
                print(f"  Response error: {response.text[:500]}")
                if attempt == MAX_RETRIES - 1:
                    raise Exception(f"LM Studio returned status {response.status_code}: {response.text[:500]}")
                time.sleep(RETRY_DELAY)
                continue

            result = response.json()
            print(f"  Response received, content length: {len(result.get('choices', []))} choices")

            if not result.get("choices"):
                if attempt == MAX_RETRIES - 1:
                    raise Exception("LM Studio returned empty response")
                time.sleep(RETRY_DELAY)
                continue

            content = result["choices"][0]["message"]["content"]
            print(f"  Extracted {len(content)} characters")
            return content

        except requests.exceptions.RequestException as e:
            print(f"  Network error: {str(e)}")
            if attempt == MAX_RETRIES - 1:
                raise Exception(f"LM Studio request failed after {MAX_RETRIES} attempts: {str(e)}")
            print(f"  Retrying in {RETRY_DELAY} seconds...")
            time.sleep(RETRY_DELAY)


def save_notes_to_file(all_text: str, output_dir: Path) -> Path:
    """
    Save all extracted text as a single markdown file.

    Args:
        all_text: All OCR text from all pages
        output_dir: Output directory path

    Returns:
        Path to saved file
    """
    # Create filename with timestamp
    timestamp = datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
    filename = f"notes-{timestamp}.md"
    filepath = output_dir / filename

    # Calculate page count
    page_count = len(all_text.split("\n\n"))

    # Write markdown file
    with open(filepath, "w", encoding="utf-8") as f:
        f.write("# Extracted Notes\n\n")
        f.write("**Generated:** " + str(datetime.now().strftime('%Y-%m-%d %H:%M:%S')) + "\n\n")
        f.write(f"**Total Pages:** {page_count}\n\n")
        f.write("---\n\n")
        f.write(all_text)

    print(f"Saved: {filename}")
    return filepath


def save_page_to_file(page_text: str, page_num: int, output_dir: Path) -> Path:
    """
    Save a single page's extracted text as a markdown file.

    Args:
        page_text: OCR text from a single page
        page_num: Page number (1-indexed)
        output_dir: Output directory path

    Returns:
        Path to saved file
    """
    timestamp = datetime.now().strftime("%Y-%m-%d")
    filename = f"{timestamp}-pg-{page_num:03d}.md"
    filepath = output_dir / filename

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(f"# Page {page_num}\n\n")
        f.write(f"**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
        f.write(page_text)

    print(f"  Saved page {page_num}: {filename}")
    return filepath


def load_progress(output_dir: Path) -> dict:
    """
    Load processing progress from a JSON file.

    Args:
        output_dir: Output directory path

    Returns:
        Dictionary with progress information
    """
    progress_file = output_dir / "processing_progress.json"
    if progress_file.exists():
        with open(progress_file, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"processed_pages": [], "last_error": None}


def save_progress(output_dir: Path, processed_pages: List[int], last_error: Optional[str] = None):
    """
    Save processing progress to a JSON file.

    Args:
        output_dir: Output directory path
        processed_pages: List of page numbers that have been processed
        last_error: Optional error message from last failed attempt
    """
    progress_file = output_dir / "processing_progress.json"
    with open(progress_file, "w", encoding="utf-8") as f:
        json.dump({
            "processed_pages": processed_pages,
            "last_error": last_error,
            "timestamp": datetime.now().isoformat()
        }, f, indent=2)


def is_page_blank(text: str) -> bool:
    """
    Check if extracted text appears to be blank or only contains scratched-through content.

    Args:
        text: Extracted text from a page

    Returns:
        True if page appears blank, False otherwise
    """
    # Remove whitespace and check if empty
    stripped = text.strip()
    if not stripped:
        return True

    # Check for common patterns that indicate scratched-through text
    # or pages with no actual content
    blank_indicators = [
        "scratch", "crossed out", "deleted", "struck through",
        "not applicable", "n/a", "blank page", "empty",
        "no text", "nothing", "none", "not relevant"
    ]

    # Check if text is mostly whitespace or common blank indicators
    lower_text = stripped.lower()
    for indicator in blank_indicators:
        if indicator in lower_text:
            # If the indicator is the main content, consider it blank
            words = stripped.split()
            if len(words) <= 3 and indicator in words:
                return True

    return False


def process_pdf(pdf_path: str, output_dir: str = OUTPUT_DIR, model: str = DEFAULT_MODEL) -> List[Path]:
    """
    Main orchestration function to process PDF and extract notes.

    Args:
        pdf_path: Path to input PDF file
        output_dir: Output directory for markdown files
        model: LM Studio model name

    Returns:
        List of paths to saved markdown files
    """
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    print(f"Processing PDF: {pdf_path}")
    print(f"Output directory: {output_path}")
    print(f"Using model: {model}")

    # Load existing progress for resumption
    progress = load_progress(output_path)
    processed_pages = progress.get("processed_pages", [])
    last_error = progress.get("last_error")

    if processed_pages:
        print(f"\nFound {len(processed_pages)} previously processed pages. Resuming from page {processed_pages[-1] + 1}...")

    # Convert PDF to images
    images = convert_pdf_to_images(pdf_path)

    # Process each page and collect all text
    all_text = []
    for i, image in enumerate(images, 1):
        # Skip already processed pages
        if i in processed_pages:
            print(f"\nSkipping page {i} (already processed)")
            continue

        print(f"\nProcessing page {i}/{len(images)}...")
        try:
            ocr_response = send_to_lm_studio(image, model)

            # Validate that we got meaningful text
            if is_page_blank(ocr_response):
                print(f"  Page {i} appears to be blank or contain only scratched-through text. Skipping.")
                # Still save progress so we don't retry this page
                processed_pages.append(i)
                save_progress(output_path, processed_pages, None)
                continue

            all_text.append(ocr_response)
            print(f"  Extracted text from page {i}")

            # Save intermediate markdown file for resumability
            temp_md_path = save_page_to_file(ocr_response, i, output_path)
            print(f"  Saved intermediate file: {temp_md_path.name}")

            # Update progress
            processed_pages.append(i)
            save_progress(output_path, processed_pages, None)

        except Exception as e:
            print(f"  Error processing page {i}: {str(e)}")
            import traceback
            traceback.print_exc()
            # Save progress with error info
            save_progress(output_path, processed_pages, str(e))
            continue

    # Combine all text
    combined_text = "\n\n".join(all_text)

    # Save all notes to a single file
    try:
        filepath = save_notes_to_file(combined_text, output_path)
        saved_files = [filepath]
    except Exception as e:
        print(f"  Error saving notes: {str(e)}")
        saved_files = []

    # Clean up progress file on successful completion
    progress_file = output_path / "processing_progress.json"
    if progress_file.exists():
        progress_file.unlink()
        print(f"\nCleaned up progress file: {progress_file}")

    print(f"\n{'='*60}")
    print(f"Processing complete!")
    print(f"Total pages processed: {len(images)}")
    print(f"Total text extracted: {len(combined_text)} characters")
    print(f"Files saved: {len(saved_files)}")
    print(f"Output directory: {output_path.absolute()}")
    print(f"{'='*60}")

    return saved_files


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Extract handwritten notes from PDFs into a single markdown file."
    )
    parser.add_argument(
        "--pdf",
        required=True,
        help="Path to input PDF file",
    )
    parser.add_argument(
        "--output",
        default=OUTPUT_DIR,
        help=f"Output directory for markdown files (default: {OUTPUT_DIR})",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"LM Studio model name (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=IMAGE_DPI,
        help=f"Image DPI for PDF conversion (default: {IMAGE_DPI})",
    )

    args = parser.parse_args()

    try:
        saved_files = process_pdf(
            pdf_path=args.pdf,
            output_dir=args.output,
            model=args.model,
        )
        sys.exit(0)
    except Exception as e:
        print(f"Error: {str(e)}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
