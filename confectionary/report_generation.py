"""
this script contains helper functions to generate a PDF report from a list of entries, including paragraph splitting by coherence, and a table of contents.
"""

import math
import warnings
from pathlib import Path

import gensim.downloader as api
import joblib
import nltk
from nltk.tokenize.punkt import PunktTokenizer
from sklearn.feature_extraction.text import CountVectorizer
from textsplit.algorithm import split_optimal
from textsplit.tools import SimpleSentenceTokenizer, get_penalty, get_segments

model_storage_loc = Path("models")  # relative to the current working directory

# layout of the table of contents, sizes in points and spacing in mm
TOC_TITLE_SIZE = 16
TOC_ENTRY_SIZE = 12
TOC_SPACE_ABOVE_TITLE = 20
TOC_SPACE_BELOW_TITLE = 15


def load_word2vec_model(
    word2vec_model: str = "glove-wiki-gigaword-100",
    storage_loc=model_storage_loc,
    verbose=False,
):
    """
    Loads a word2vec model through the gensim.data api.

        See this repo for more details: https://github.com/piskvorky/gensim-data
        the print_api_info() function will print the available models to load.

    :param word2vec_model: Name of the model to load, or path to a .pkl file that this function saved earlier. Default is "glove-wiki-gigaword-100"
    :param storage_loc: Location to store the model locally, defaults to current working directory as a subdirectory called "models"
    :param verbose: bool, default False, print the model info

    :return: Word2Vec model, a gensim.models.keyedvectors.Word2VecKeyedVectors object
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
        model = api.load(word2vec_model)
        storage_loc.mkdir(parents=True, exist_ok=True)
        joblib.dump(model, model_path, compress=True)
        if verbose:
            print(f"Saved model to {model_path}")
    print(f"\nLoaded word2vec model {word2vec_model}")
    return model


def get_TOC_capacity(pdf):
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
    n_entries: int, title_thresh: int = 39, std_thresh: int = 60, verbose=False
):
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
    """
    if n_entries < 1:
        raise ValueError(f"require >=1 entry to estimate # pages, got {n_entries}")
    remaining = max(0, n_entries - title_thresh)  # entries not on the title page
    toc_pages = 1 + math.ceil(remaining / std_thresh)
    if verbose:
        print(f"\nTOC has {n_entries} entries, will use {toc_pages} page(s)\n")
    return toc_pages


def load_punkt(nltk_usepunkt=True):
    """
    load_punkt - loads the punkt sentence tokenizer from nltk, and downloads its data if needed.

    Parameters
    ----------
    nltk_usepunkt : bool, optional, default True

    Returns
    -------
    punkt_sent_tokenizer : nltk.tokenize.punkt.PunktTokenizer, or None if nltk_usepunkt is False
    """
    if not nltk_usepunkt:
        return None
    try:
        return PunktTokenizer("english")
    except LookupError:
        nltk.download("punkt_tab")
        return PunktTokenizer("english")


def split_to_pars(
    full_text,
    wordvectors,
    use_punkt=False,
    sent_detector=None,
    segment_len=5,
    verbose=False,
):
    """
    split_to_pars - splits a string into paragraphs using the punkt sentence tokenizer or default

    Parameters
    ----------
    full_text : str, the full text to split into paragraphs
    wordvectors : gensim.models.KeyedVectors, the word2vec model to use for word embeddings
    use_punkt : bool, optional, default False
    sent_detector : [type], optional, default None, the punkt sentence tokenizer to use for splitting
    segment_len : int, optional, default 5, the length of the segments to use for word embeddings
    verbose : bool, optional, default False

    Returns
    -------
    list of str, the paragraphs of the text
    """
    if verbose:
        print(f"Splitting text into paragraphs using {segment_len}-word segments")
    sent_detector = (
        load_punkt(use_punkt) if use_punkt and sent_detector is None else sent_detector
    )
    if use_punkt:
        sentenced_text = sent_detector.tokenize(full_text.strip())
    else:
        sentence_tokenizer = SimpleSentenceTokenizer()
        sentenced_text = sentence_tokenizer(full_text)

    # both parameters definitely will change depending on application
    if len(sentenced_text) <= segment_len:
        # fewer sentences than one segment, so the text is a single paragraph
        return [full_text.strip()]

    vecr = CountVectorizer(vocabulary=wordvectors.key_to_index)
    sentence_vectors = vecr.transform(sentenced_text).dot(wordvectors.vectors)
    try:
        penalty = get_penalty([sentence_vectors], segment_len)
        optimal_segmentation = split_optimal(sentence_vectors, penalty)
    except (AssertionError, ValueError) as e:
        # e.g. none of the words are in the model's vocabulary
        warnings.warn(f"Unable to split text into paragraphs: {e!r}")
        return [full_text.strip()]
    # segmented_text is a list of lists. The first level is segment and the second is sentences in the segment
    segmented_text = get_segments(sentenced_text, optimal_segmentation)
    paragraphs = [" ".join(segment) for segment in segmented_text]
    # strip whitespace from the beginning and end of each paragraph
    paragraphs = [p.strip(" ") for p in paragraphs]
    return paragraphs


def print_pdf_margin_info(the_pdf):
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


def p_outside(pdf, text, **kwargs):
    """
    p_outside - prints text outside the margins of the pdf

    """
    # if you want to set align="C" you need to pass it in as a **kwargs
    pdf.multi_cell(
        w=pdf.epw, h=pdf.font_size, text=text, new_x="LMARGIN", new_y="NEXT", **kwargs
    )


def render_toc(pdf, outline, title="Table of Contents", verbose=False):
    """
    render_toc - renders the outline of the pdf

    Parameters
    ----------
    pdf : FPDF object, the pdf to render the outline for
    outline : list of dicts, the outline to render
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
