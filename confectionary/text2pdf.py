"""
Convert all text files in a directory to ONE pdf, with a table of contents.

confectionary -i /path/to/input/dir -o /path/to/output/dir will create one pdf from all txt files in the input directory and save it to the output directory. Add -r to load files recursively.
"""

import argparse
import pprint as pp
import re
import sys
from pathlib import Path

from tqdm.auto import tqdm

from confectionary.pdf import PDF
from confectionary.report_generation import (
    estimate_TOC_pages,
    get_TOC_capacity,
    render_toc,
)
from confectionary.utils import (
    get_seq2replace,
    get_timestamp,
    get_user,
    load_files_ext,
    print_api_info,
    remove_terms,
    simple_rename,
)


def save_pdf(
    pdf: PDF,
    output_dir: str | Path,
    detailed_timestamp: bool = True,
    be_verbose: bool = False,
) -> Path:
    """
    save_pdf - writes the PDF to a file that is named after its key phrase, timestamp, and margin type

    Parameters
    ----------
    pdf : PDF, required, the PDF to save
    output_dir : str or pathlib.Path, required, the directory to write to. Created if it doesn't exist
    detailed_timestamp : bool, optional, whether to add the time to the filename in addition to the date. Defaults to True
    be_verbose : bool, optional, whether to print verbose output. Defaults to False.

    Returns
    -------
    pathlib.Path, the path to the output PDF file.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    # the key phrase is free text, so replace characters that aren't allowed in filenames
    file_stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", pdf.key_phrase)
    margin_type = "ewriter" if pdf.is_ewriter else "standard"
    timestamp = get_timestamp(detailed=detailed_timestamp)
    _out = output_dir / f"{file_stem}_txt2pdf_{timestamp}_{margin_type}.pdf"
    pdf.output(_out)
    if be_verbose:
        print(f"\nPDF file written to {_out}")
    return _out


def str_to_pdf(
    text: str,
    output_dir: str | Path | None = None,
    key_phrase: str | None = None,
    create_ewriter_notes: bool = False,
    do_paragraph_splitting: bool = True,
    word2vec_model: str = "glove-wiki-gigaword-100",
    be_verbose: bool = False,
) -> Path:
    """
    str_to_pdf - the most basic version, creates a PDF with no table of contents with a string as input.

    Parameters
    ----------
    text : str, required, the text to be converted to PDF
    output_dir : str or pathlib.Path, optional, the directory to write the output PDF to. Defaults to None, which will write to the current working directory.
    key_phrase : str, optional, the key phrase to be used to identify the file. Defaults to None, which will use the timestamp.
    create_ewriter_notes : bool, optional, whether to create ewriter notes. Defaults to False.
    do_paragraph_splitting : bool, optional, whether to split the text into paragraphs. Defaults to True.
    word2vec_model : str, optional, the word2vec model to use. Defaults to "glove-wiki-gigaword-100".
    be_verbose : bool, optional, whether to print verbose output. Defaults to False.

    Returns
    -------
    pathlib.Path, the path to the output PDF file.
    """
    output_dir = Path.cwd() if output_dir is None else Path(output_dir)
    key_phrase = (
        f"Confectionary text2pdf - {get_timestamp()}"
        if key_phrase is None
        else key_phrase
    )
    pdf = PDF(
        orientation="P",
        unit="mm",
        format="A4",
        is_ewriter=create_ewriter_notes,
        key_phrase=key_phrase,
        split_paragraphs=do_paragraph_splitting,
    )
    title = f"{key_phrase}"
    pdf.set_title(title)
    pdf.set_author(get_user())

    pdf.update_margins()  # update formatting
    pdf.update_title_formats()

    pdf.add_page()

    pdf.write_big_title(title)
    pdf.generic_text(
        text,
        split_paragraphs=do_paragraph_splitting,
        word2vec_model=word2vec_model,
    )

    return save_pdf(pdf, output_dir, be_verbose=be_verbose)


def file_to_pdf(
    filepath: str | Path,
    output_dir: str | Path | None = None,
    key_phrase: str | None = None,
    intro_text: str | None = None,
    create_ewriter_notes: bool = False,
    do_paragraph_splitting: bool = True,
    word2vec_model: str = "glove-wiki-gigaword-100",
    keywords_enabled: bool = True,
    be_verbose: bool = False,
) -> Path:
    """
    file_to_pdf - create a pdf from a single text file.

    Parameters
    ----------
    filepath : str or pathlib.Path, required, the path to the file to be converted to PDF.
    output_dir : str or pathlib.Path, optional, the directory to write the output PDF to. Defaults to None, which will write to the directory of the input file.
    key_phrase : str, optional, the key phrase to be used to identify the file. Defaults to None, which will use the filename.
    intro_text : str, optional, the text to be added to the beginning of the file. Defaults to None, which will not add any text.
    create_ewriter_notes : bool, optional, whether to create ewriter notes. Defaults to False.
    do_paragraph_splitting : bool, optional, whether to split the text into paragraphs. Defaults to True.
    word2vec_model : str, optional, the word2vec model to use. Defaults to "glove-wiki-gigaword-100".
    keywords_enabled : bool, optional, whether to add keywords to the end of a long text. Defaults to True.
    be_verbose : bool, optional, whether to print verbose output. Defaults to False.

    Returns
    -------
    pathlib.Path, the path to the output PDF file.
    """
    src_path = Path(filepath)
    output_dir = src_path.parent if output_dir is None else Path(output_dir)
    key_phrase = f"{src_path.stem} - text2pdf" if key_phrase is None else key_phrase
    pdf = PDF(
        orientation="P",
        unit="mm",
        format="A4",
        is_ewriter=create_ewriter_notes,
        key_phrase=key_phrase,
        split_paragraphs=do_paragraph_splitting,
        keywords_enabled=keywords_enabled,
    )
    title = f"{key_phrase}"
    pdf.set_title(title)
    pdf.set_author(get_user())

    pdf.update_margins()  # update formatting
    pdf.update_title_formats()

    if intro_text is not None:
        pdf.add_page()
        pdf.comment_text(intro_text, preamble="")
    if be_verbose:
        print(f"attempting to print {src_path.name}")
    pdf.print_chapter(
        filepath=str(src_path.resolve()),
        num=1,
        title=key_phrase,
        word2vec_model=word2vec_model,
    )
    # save the generated file
    return save_pdf(pdf, output_dir, be_verbose=be_verbose)


def dir_to_pdf(
    input_dir: str | Path,
    output_dir: str | Path | None = None,
    extension: str = ".txt",
    recurse: bool = False,
    key_phrase: str | None = None,
    intro_text: str | None = None,
    toc_comments: str | None = None,
    create_ewriter_notes: bool = False,
    do_paragraph_splitting: bool = True,
    word2vec_model: str = "glove-wiki-gigaword-100",
    keywords_enabled: bool = True,
    be_verbose: bool = False,
) -> Path:
    """
    dir_to_pdf - converts all files in a directory 'input_dir' with extension 'extension' to a single pdf.

    Parameters
    ----------
    input_dir : str or pathlib.Path, the path to the directory containing the files to convert into a single PDF.
    output_dir : str or pathlib.Path, optional, the path to the directory to write the output to, in a subfolder named "text-to-PDF". Defaults to input_dir
    extension : str, optional, the extension of the files to convert when iterating through the directory. Defaults to ".txt".
    recurse : bool, optional, whether to load files recursively from the input directory. Defaults to False
    key_phrase : str, optional, the key phrase to identify the conversion instance. Defaults to None
    intro_text : str, optional, the text to be written at the top of the output file. Defaults to None, which will name the folder that the text was loaded from
    toc_comments : str, optional, the text to be written below intro_text, above the table of contents. Defaults to None, which will explain how to use its links
    create_ewriter_notes : bool, optional, whether to write the output to ewriter format (narrow text width). Defaults to False
    do_paragraph_splitting : bool, optional, whether to split the text into paragraphs. Defaults to True
    word2vec_model : str, optional, the word2vec model to use. Defaults to "glove-wiki-gigaword-100".
    keywords_enabled : bool, optional, whether to add keywords to the end of long chapters. Defaults to True
    be_verbose : bool, optional, whether to print verbose output. Defaults to False

    Returns
    -------
    pathlib.Path, the path to the output file

    Raises
    ------
    FileNotFoundError, if there are no files with the extension in input_dir, or there is no model named word2vec_model
    """

    src_dir = Path(input_dir)
    out_dir = Path(output_dir) if output_dir else src_dir
    key_phrase = "Confectionary txt2pdf" if key_phrase is None else key_phrase

    out_p_full = out_dir / "text-to-PDF"

    approved_files = load_files_ext(
        src_dir, ext=extension, recursive=recurse, verbose=be_verbose
    )
    if not approved_files:
        raise FileNotFoundError(f"No {extension} files found in {src_dir}")
    if be_verbose:
        pp.pprint([f.name for f in approved_files])
    print(f"{len(approved_files)} files found matching extension {extension}")

    pdf = PDF(
        orientation="P",
        unit="mm",
        format="A4",
        is_ewriter=create_ewriter_notes,
        key_phrase=key_phrase,
        split_paragraphs=do_paragraph_splitting,
        keywords_enabled=keywords_enabled,
    )
    title = f"{key_phrase}"
    pdf.set_title(title)
    pdf.set_author(get_user())

    pdf.update_margins()  # update formatting
    pdf.update_title_formats()

    pdf.add_page()

    pdf.write_big_title(title)

    # write comments
    if intro_text is None:
        intro_text = (
            "The below text was loaded from a folder. The files are sorted by the first number in their name, "
            f"then alphabetically. The name of the parent folder is: {src_dir.resolve().name}"
        )
    if toc_comments is None:
        toc_comments = (
            "Click on chapters in the TOC to be linked there. "
            "Click on the page footer (bottom right on any page) to return to the TOC."
        )
    pdf.comment_text(intro_text, 10)
    pdf.ln(1)
    pdf.comment_text(toc_comments, 14)

    # add a table of contents
    first_page_entries, next_page_entries = get_TOC_capacity(pdf)
    if first_page_entries < 1:  # long comments, no space left on this page
        pdf.add_page()
        first_page_entries, next_page_entries = get_TOC_capacity(pdf)
    toc_pages = estimate_TOC_pages(
        len(approved_files),
        title_thresh=first_page_entries,
        std_thresh=next_page_entries,
        verbose=be_verbose,
    )
    pdf.toc_page = pdf.page_no()
    pdf.insert_toc_placeholder(render_toc, pages=toc_pages)

    seq2replace = get_seq2replace()  # define words to replace in the chapter names

    if be_verbose:
        print("\nPrinting Chapters to PDF")
    pbar = tqdm(approved_files, desc="Building Chapters in PDF file")
    for i, textfile in enumerate(pbar, start=1):
        out_name = simple_rename(textfile, max_char_orig=75, no_ext=True).lower()
        # clean up filename, unless that removes all of it
        out_name = remove_terms(out_name, seq2replace) or textfile.stem
        out_name = out_name[0].upper() + out_name[1:]  # capitalize first letter
        if be_verbose:
            print(f"attempting chapter {i} - filename: {out_name}")
        pdf.print_chapter(
            filepath=str(textfile.resolve()),
            num=i,
            title=out_name,
            word2vec_model=word2vec_model,
            new_page=i > 1,  # the table of contents already starts a new page
        )

    # save the generated file
    return save_pdf(pdf, out_p_full, detailed_timestamp=False, be_verbose=be_verbose)


def get_parser() -> argparse.ArgumentParser:
    """
    get_parser - a helper function for the argparse module

    Returns
    -------
    argparse.ArgumentParser, the parser for the command line options
    """
    parser = argparse.ArgumentParser(
        prog="confectionary",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "-i",
        "--input-dir",
        required=False,
        default=None,
        type=Path,
        help="path to directory containing input files. Required if not using the --api-info flag",
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        required=False,
        default=None,
        type=Path,
        help="path to directory to write output files (new folder created). Defaults to input-dir",
    )
    parser.add_argument(
        "-kw",
        "--keywords",
        required=False,
        default=None,
        type=str,
        help="some key words or phrases to help identify the output file",
    )
    parser.add_argument(
        "-e",
        "--ewriter-notes",
        required=False,
        default=False,
        action="store_true",
        help="if set, will write the output to ewriter format (narrow text width)",
    )
    parser.add_argument(
        "--no-split",
        required=False,
        default=False,
        action="store_true",
        help="if set, will not split the text into paragraphs (faster, less readable)",
    )
    parser.add_argument(
        "-m",
        "--model",
        required=False,
        default="glove-wiki-gigaword-100",
        type=str,
        help="the word2vec model to use (default: %(default)s)",
    )
    parser.add_argument(
        "-r",
        "--recursive",
        required=False,
        default=False,
        action="store_true",
        help="whether to load files recursively from the input directory",
    )
    parser.add_argument(
        "--no-keywords",
        default=False,
        action="store_true",
        help="if set, will not add keywords to the PDF",
    )
    parser.add_argument(
        "--api-info",
        required=False,
        default=False,
        action="store_true",
        help="print the available word2vec models in the gensim API and exit",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        required=False,
        default=False,
        action="store_true",
        help="whether to print verbose output",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    """
    main - run the command line tool

    Parameters
    ----------
    argv : list, optional, the command line arguments. Defaults to None, which will use sys.argv

    Returns
    -------
    int, the exit code
    """
    parser = get_parser()
    args = parser.parse_args(argv)

    if args.api_info:
        print_api_info(verbose=args.verbose)
        return 0
    if args.input_dir is None:
        parser.error("no input directory specified, pass one with the -i flag")
    if not args.input_dir.is_dir():
        parser.error(f"not a directory: {args.input_dir}")

    try:
        _finished_pdf_loc = dir_to_pdf(
            input_dir=args.input_dir,
            output_dir=args.output_dir,
            key_phrase=args.keywords,
            create_ewriter_notes=args.ewriter_notes,
            do_paragraph_splitting=not args.no_split,
            word2vec_model=args.model,
            be_verbose=args.verbose,
            recurse=args.recursive,
            keywords_enabled=not args.no_keywords,
        )
    except FileNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130

    print(f"\nPDF file written to {_finished_pdf_loc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
