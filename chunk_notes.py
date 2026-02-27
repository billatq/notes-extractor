#!/usr/bin/env python3
"""
Chunk a large markdown file with notes into small files for each note.

Notes are identified by date patterns (e.g., 2026-02-08, 2026-02-09A).
Titles are extracted when present (lines immediately before dates).
When no title is present, titles are inferred using an LLM (LM Studio).
"""

import re
import os
import base64
import json
import requests
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Tuple, Optional


def parse_date_pattern(line: str) -> Optional[str]:
    """
    Check if a line matches a date pattern.

    Patterns:
    - YYYY-MM-DD (e.g., 2026-02-08)
    - YYYY-MM-DD[A-Z] (e.g., 2026-02-09A)

    Returns the date string if matched, None otherwise.
    """
    # Match date patterns
    date_pattern = r'^(\d{4}-\d{2}-\d{2}[A-Z]?)\s*$'
    match = re.match(date_pattern, line.strip())
    if match:
        return match.group(1)
    return None


def extract_title_before_date(content: str, date_pos: int) -> Optional[str]:
    """
    Extract the title that appears immediately before a date.

    Looks for the last non-empty line before the date that doesn't
    look like a date pattern or list item.
    """
    # Get lines before the date
    lines_before = content[:date_pos].split('\n')

    # Find the last non-empty line that's not a date pattern
    for line in reversed(lines_before):
        stripped = line.strip()
        if not stripped:
            continue
        if parse_date_pattern(stripped):
            continue
        if stripped.startswith(('-', '*', '•', '• ')):
            continue
        # This looks like a title
        return stripped

    return None


def infer_title(note_content: str, lm_studio_url: str = "http://localhost:1234/v1/chat/completions", model: str = "qwen/qwen3-vl-8b") -> str:
    """
    Infer a title from note content using an LLM.

    Args:
        note_content: The content of the note
        lm_studio_url: URL for LM Studio API
        model: Model name to use for inference

    Returns:
        A title inferred from the content
    """
    # Create a prompt for the LLM
    prompt = f"""Given the following note content, create a concise, descriptive title (max 10 words).
The title should capture the main topic or purpose of the note.

Note content:
{note_content}

Title:"""

    try:
        # Send request to LM Studio
        response = requests.post(
            lm_studio_url,
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": "You are a helpful assistant that creates concise, descriptive titles for notes."},
                    {"role": "user", "content": prompt}
                ],
                "max_tokens": 4096,
                "temperature": 0.3
            },
            timeout=60
        )

        if response.status_code == 200:
            result = response.json()
            title = result['choices'][0]['message']['content'].strip()
            # Remove quotes if present
            title = title.strip('"\'')
            return title if title else 'Untitled Note'
        else:
            print(f"Warning: LLM request failed with status {response.status_code}")
            print(f"Response: {response.text}")
            return 'Untitled Note'

    except Exception as e:
        print(f"Warning: LLM inference failed: {e}")
        return 'Untitled Note'


def chunk_notes(input_file: str, output_dir: str = None, lm_studio_url: str = None, model: str = None) -> List[str]:
    """
    Chunk a markdown file with notes into individual note files using a state machine.

    Args:
        input_file: Path to the input markdown file
        output_dir: Directory to save chunked notes (defaults to timestamped directory)
        lm_studio_url: URL for LM Studio API
        model: Model name to use for title inference

    Returns:
        List of created output file paths
    """
    # Read the input file
    with open(input_file, 'r', encoding='utf-8') as f:
        content = f.read()

    # Determine output directory
    if output_dir is None:
        # Create timestamped directory name
        timestamp = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
        output_dir = f'chunked_notes_{timestamp}'

    # Create output directory if it doesn't exist
    os.makedirs(output_dir, exist_ok=True)

    # State machine to extract notes
    lines = content.split('\n')
    notes = []
    current_note = {
        'date': None,
        'title': None,
        'content_lines': []
    }
    in_note = False

    for line in lines:
        line_stripped = line.strip()

        # Check if this is a date (start of new note)
        date = parse_date_pattern(line_stripped)
        if date:
            # Save the previous note if we were in one
            if in_note and current_note['content_lines']:
                notes.append(current_note.copy())

            # Start a new note
            current_note = {
                'date': date,
                'title': None,
                'content_lines': []
            }
            in_note = True
            continue

        # Check if this is an END marker (end of current note)
        if line_stripped == 'END':
            if in_note:
                # Save the current note
                notes.append(current_note.copy())
                in_note = False
            continue

        # If we're in a note, add the line to content
        if in_note:
            current_note['content_lines'].append(line)

    # Don't forget the last note
    if in_note and current_note['content_lines']:
        notes.append(current_note.copy())

    if not notes:
        print(f"No notes found in {input_file}")
        return []

    # Infer titles for notes without titles
    for note in notes:
        if not note['title']:
            note_content = '\n'.join(note['content_lines'])
            note['title'] = infer_title(note_content, lm_studio_url, model)

    # Create output files
    output_files = []
    for note in notes:
        # Create filename from date and title
        # Sanitize title for filename
        safe_title = re.sub(r'[^\w\s-]', '', note['title']).strip()
        safe_title = re.sub(r'[-\s]+', '-', safe_title)
        filename = f"{note['date']}_{safe_title}.md"
        filepath = os.path.join(output_dir, filename)

        # Create markdown content with header
        markdown_content = f"""# {note['title']}

**Date:** {note['date']}

---

{chr(10).join(note['content_lines'])}

---
*Extracted from {os.path.basename(input_file)}*
"""

        # Write the file
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(markdown_content)

        output_files.append(filepath)
        print(f"Created: {filepath}")

    return output_files


def main():
    import argparse

    parser = argparse.ArgumentParser(
        description='Chunk a markdown file with notes into individual note files'
    )
    parser.add_argument(
        'input_file',
        help='Path to the input markdown file'
    )
    parser.add_argument(
        '-o', '--output-dir',
        default=None,
        help='Directory to save chunked notes (default: timestamped directory)'
    )
    parser.add_argument(
        '--lm-studio-url',
        default='http://localhost:1234/v1/chat/completions',
        help='URL for LM Studio API (default: http://localhost:1234/v1/chat/completions)'
    )
    parser.add_argument(
        '--model',
        default='qwen/qwen3-vl-8b',
        help='Model name to use for title inference (default: qwen/qwen3-vl-8b)'
    )

    args = parser.parse_args()

    # Check if input file exists
    if not os.path.exists(args.input_file):
        print(f"Error: File '{args.input_file}' not found")
        return 1

    # Chunk the notes
    output_files = chunk_notes(args.input_file, args.output_dir, args.lm_studio_url, args.model)

    print(f"\nSuccessfully created {len(output_files)} note files")
    return 0


if __name__ == '__main__':
    exit(main())