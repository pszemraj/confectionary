"""
this script contains helper functions to generate a PDF report from a list of entries, including paragraph splitting by coherence, and a table of contents.
"""

import math
import warnings
from pathlib import Path
from typing import TYPE_CHECKING, Any

import gensim.downloader as api
import joblib
from fpdf import FPDF
from gensim.models import KeyedVectors
from segtok.segmenter import split_multi
from sklearn.feature_extraction.text import CountVectorizer
from textsplit.algorithm import split_greedy, split_optimal
from textsplit.tools import get_segments

if TYPE_CHECKING:  # this module is internal to fpdf2, so don't depend on it at runtime
    from fpdf.outline import OutlineSection

model_storage_loc = Path("models")  # relative to the current working directory

# layout of the table of contents, sizes in points and spacing in mm
TOC_TITLE_SIZE = 16
TOC_ENTRY_SIZE = 12
TOC_SPACE_ABOVE_TITLE = 20
TOC_SPACE_BELOW_TITLE = 15


def load_word2vec_model(
    word2vec_model: str = "glove-wiki-gigaword-100",
    storage_loc: str | Path = model_storage_loc,
    verbose: bool = False,
) -> KeyedVectors:
    """
    Loads a word2vec model from a local file. If there isn't one, downloads the model through the gensim.downloader api and saves it.

        See this repo for more details: https://github.com/piskvorky/gensim-data
        the print_api_info() function will print the available models to load.

    :param word2vec_model: Name of the model to load, or path to a .pkl file that this function saved earlier. Default is "glove-wiki-gigaword-100"
    :param storage_loc: Location to store the model locally, defaults to current working directory as a subdirectory called "models"
    :param verbose: bool, default False, print which file the model is loaded from or saved to

    :return: Word2Vec model, a gensim.models.KeyedVectors object
    :raises FileNotFoundError: if there is no local file or gensim model with this name
    """
    storage_loc = Path(storage_loc)

    # check if an existing .pkl file exists with the same name, otherwise load it
    model_path = Path(word2vec_model)
    if not model_path.is_file():
        model_path = storage_loc / f"{word2vec_model}.pkl"
    if model_path.is_file():
        if verbose:
            print(f"\nLoading existing word2vec model from {model_path}")
        model = joblib.load(model_path)
    else:
        print(
            f"\nNo local model file - downloading {word2vec_model} from gensim-data API"
        )
        try:
            model = api.load(word2vec_model)
        except ValueError as e:
            raise FileNotFoundError(
                f"unable to load word2vec model {word2vec_model!r}: {e}"
            ) from e
        storage_loc.mkdir(parents=True, exist_ok=True)
        # save under a temporary name first, so an interrupted run doesn't leave a broken file
        tmp_path = model_path.with_name(f"{model_path.name}.part")
        joblib.dump(model, tmp_path, compress=True)
        tmp_path.replace(model_path)
        if verbose:
            print(f"Saved model to {model_path}")
    print(f"\nLoaded word2vec model {word2vec_model}")
    return model


def get_TOC_capacity(pdf: FPDF) -> tuple[int, int]:
    """
    get_TOC_capacity - computes how many entries of the table of contents fit on its pages

    Parameters
    ----------
    pdf : FPDF object, positioned where the table of contents will start

    Returns
    ------
    tuple of int, the number of entries that fit on the first page and on each page after it. The first is
                    less than 1 if there is no room to start the table of contents on the current page
    """
    entry_height = TOC_ENTRY_SIZE / pdf.k
    title_height = (
        TOC_SPACE_ABOVE_TITLE + TOC_TITLE_SIZE / pdf.k + TOC_SPACE_BELOW_TITLE
    )
    first_page = pdf.page_break_trigger - (pdf.y + title_height)
    next_pages = pdf.page_break_trigger - pdf.t_margin
    return math.floor(first_page / entry_height), math.floor(next_pages / entry_height)


def estimate_TOC_pages(
    n_entries: int, title_thresh: int = 39, std_thresh: int = 60, verbose: bool = False
) -> int:
    """
    estimate_TOC_pages - computes the number of pages required for the table of contents

    Parameters
    ----------
    n_entries : int, the number of entries in the report
    title_thresh : int, the number of entries that fit on the first page, below the title
    std_thresh : int, the number of entries that fit on each following page
    verbose : bool, default False, print the number of pages estimated

    Returns
    ------
    int, the number of pages to save for TOC

    Raises
    ------
    ValueError, if n_entries is less than 1
    """
    if n_entries < 1:
        raise ValueError(f"require >=1 entry to estimate # pages, got {n_entries}")
    remaining = max(0, n_entries - title_thresh)  # entries not on the title page
    toc_pages = 1 + math.ceil(remaining / std_thresh)
    if verbose:
        print(f"\nTOC has {n_entries} entries, will use {toc_pages} page(s)\n")
    return toc_pages


def split_to_pars(
    full_text: str,
    wordvectors: KeyedVectors,
    segment_len: int = 5,
    verbose: bool = False,
) -> list[str]:
    """
    split_to_pars - splits a string into sentences, and groups them into paragraphs by topic

    Parameters
    ----------
    full_text : str, the full text to split into paragraphs
    wordvectors : gensim.models.KeyedVectors, the word2vec model to use for word embeddings
    segment_len : int, optional, default 5, the average number of sentences in a paragraph
    verbose : bool, optional, default False, print the segment length that is used

    Returns
    -------
    list of str, the paragraphs of the text
    """
    if verbose:
        print(f"Splitting text into paragraphs using {segment_len}-sentence segments")
    sentenced_text = [s.strip() for s in split_multi(full_text) if s.strip()]

    n_splits = round(len(sentenced_text) / segment_len) - 1
    if n_splits < 1:
        # not enough sentences for two segments, so the text is a single paragraph
        return [full_text.strip()]

    vecr = CountVectorizer(vocabulary=wordvectors.key_to_index)
    sentence_vectors = vecr.transform(sentenced_text).dot(wordvectors.vectors)
    try:
        # textsplit.tools.get_penalty, but it rounds the number of splits at random
        penalty = split_greedy(sentence_vectors, max_splits=n_splits).min_gain
        optimal_segmentation = split_optimal(sentence_vectors, penalty)
    except AssertionError:
        # the penalty is 0 if all sentences look the same to the model, e.g. none of the words are in its vocabulary
        warnings.warn("Unable to split text into paragraphs, returning full text")
        return [full_text.strip()]
    # segmented_text is a list of lists. The first level is segment and the second is sentences in the segment
    segmented_text = get_segments(sentenced_text, optimal_segmentation)
    paragraphs = [" ".join(segment) for segment in segmented_text]
    # strip whitespace from the beginning and end of each paragraph
    paragraphs = [p.strip(" ") for p in paragraphs]
    return paragraphs


def print_pdf_margin_info(the_pdf: FPDF) -> None:
    """
    print_pdf_margin_info - prints the margins of the pdf

    Parameters
    ----------
    the_pdf : FPDF object, the pdf to print margins for
    """
    pdf_height = the_pdf.h
    pdf_width = the_pdf.w
    left_margin = the_pdf.l_margin
    right_margin = the_pdf.r_margin
    writeable_space = math.floor(pdf_width - left_margin - right_margin)
    print(
        f"PDF dimensions are {round(pdf_width, 3)} mm wide by {round(pdf_height, 3)} mm tall"
    )
    print(
        f"width: {round(pdf_width, 2)} mm ",
        f"The margins are  R: {right_margin} mm,  L: {left_margin} mm ",
    )
    print(f"the total useable space is {writeable_space} mm ")


def p_outside(pdf: FPDF, text: str, **kwargs: Any) -> None:
    """
    p_outside - prints text across the full width between the margins of the pdf, then moves to the start of the next line

    Parameters
    ----------
    pdf : FPDF object, the pdf to print the text to. Uses its current font and position
    text : str, the text to print, wrapped if it is longer than one line
    kwargs : Any, optional, more arguments for FPDF.multi_cell, e.g. align or link. w, h, text, new_x and new_y are already set, so passing them fails
    """
    # if you want to set align="C" you need to pass it in as a **kwargs
    pdf.multi_cell(
        w=pdf.epw, h=pdf.font_size, text=text, new_x="LMARGIN", new_y="NEXT", **kwargs
    )


def render_toc(
    pdf: FPDF,
    outline: "list[OutlineSection]",
    title: str = "Table of Contents",
    verbose: bool = False,
) -> None:
    """
    render_toc - renders the outline of the pdf

    Parameters
    ----------
    pdf : FPDF object, the pdf to render the outline for
    outline : list of fpdf.outline.OutlineSection, the outline to render, one entry per section
    title : str, optional, default "Table of Contents", the title above the entries
    verbose : bool, optional, default False, not used
    """
    # configure params
    pdf.y += TOC_SPACE_ABOVE_TITLE
    pdf.set_x(pdf.l_margin)  # was in some weird location
    pdf.set_font("Helvetica", size=TOC_TITLE_SIZE)
    pdf.set_text_color(0)
    pdf.underline = False
    p_outside(pdf, title, align="L")  # write title of TOC
    pdf.y += TOC_SPACE_BELOW_TITLE
    pdf.set_font("Courier", size=TOC_ENTRY_SIZE)

    # each entry has to fit on one line: 3 spaces, up to 4 digits of page number, and the name + dots
    line_chars = int((pdf.epw - 2 * pdf.c_margin) / pdf.get_string_width("0"))
    entry_chars = min(60, line_chars - 7)
    # iterate through items
    for section in outline:
        link = pdf.add_link()
        pdf.set_link(link, page=section.page_number)

        # get rid of the word chapter, and shorten long names
        name = pdf.normalize_text(section.name.removeprefix("Chapter "))
        name = name[: min(45, entry_chars - 5)].rstrip()
        indent = " " * section.level * 2
        dots = "." * (entry_chars - len(indent) - len(name))
        p_outside(
            pdf,
            f"{indent} {name} {dots} {section.page_number}",
            align="C",
            link=link,
        )
