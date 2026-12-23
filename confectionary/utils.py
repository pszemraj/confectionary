"""
This file contains utility functions for the project.
"""

import codecs
import os
import pprint as pp
import re
import shutil
import unicodedata
from collections.abc import Iterator, Sequence
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import gensim.downloader as api
import wordninja
import yake
from cleantext import clean
from natsort import natsorted

# Common characters missing from latin-1 that have no ASCII decomposition in Unicode.
_LATIN1_SUBSTITUTES = str.maketrans(
    {
        "\u2010": "-",  # hyphen
        "\u2011": "-",  # non-breaking hyphen
        "\u2012": "-",  # figure dash
        "\u2013": "-",  # en dash
        "\u2014": "-",  # em dash
        "\u2015": "-",  # horizontal bar
        "\u2212": "-",  # minus sign
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "\u00b7",  # bullet -> middle dot
        "\u20ac": "EUR",
        "Ł": "L",
        "ł": "l",
        "ı": "i",
        "Đ": "D",
        "đ": "d",
        "Œ": "OE",
        "œ": "oe",
    }
)


def _decode_cp1252(error: UnicodeError) -> tuple[str, int]:
    """
    _decode_cp1252 - codecs error handler that reads the bytes that failed to decode as Windows-1252

    Parameters
    ----------
    error : UnicodeError, required, the error with the input bytes and the position of the invalid ones

    Returns
    -------
    tuple[str, int], the text for the invalid bytes, and the position to continue decoding from

    Raises
    ------
    UnicodeError, the original error, if it isn't a decoding error
    """
    if not isinstance(error, UnicodeDecodeError):
        raise error
    invalid = error.object[error.start : error.end]
    return invalid.decode("cp1252", errors="replace"), error.end


# for text that should be UTF-8: read the bytes that aren't as Windows-1252, instead of dropping them
codecs.register_error("cp1252_fallback", _decode_cp1252)


def get_user() -> str:
    """get_user - returns the login name of the user running the script, or "unknown" if there is none (e.g. in a container)"""
    try:
        return os.getlogin()
    except OSError:
        return "unknown"


def get_seq2replace(additional_terms: list[str] | None = None) -> list[str]:
    """
    get_seq2replace - returns a list of terms to be replaced from text. This is used to remove "filename" stopwords from the text.

    Parameters
    ----------
    additional_terms : list, optional, default None, list of additional terms to be replaced

    Returns
    -------
    list, list of terms to be replaced
    """
    seq2replace = [
        "fins",
        "phones",
        "cons",
        "fin",
        "pegasus",
        "phone",
        "con",
        "-v-",
        "---",
        "summ",
        "sum",
        "ocr",
    ]
    if additional_terms is not None:
        seq2replace.extend(additional_terms)
    return seq2replace


def get_first_number(my_string: str) -> int | None:
    """
    get_first_number - return the first number found in a string with regex as an integer

    Parameters
    ----------
    my_string : str, required, input

    Returns
    -------
    int or None, first number found in the string, None if there isn't one
    """
    search = re.search(r"\d+", my_string)
    return None if search is None else int(search.group(0))


def remove_terms(string: str, terms: list[str]) -> str:
    """
    remove_terms - remove each term from a string where it stands alone. For example, removing "sum" and "con"
            changes "sum_economics" to "economics", not to "eomics"

    Parameters
    ----------
    string : str, required, input string
    terms : list, required, terms to be removed

    Returns
    -------
    str, the string without the terms, with underscores and repeated spaces collapsed to one space
    """
    for term in terms:
        pattern = re.escape(term)
        if term.isalnum():
            pattern = rf"(?<![^\W_]){pattern}(?![^\W_])"
        string = re.sub(pattern, " ", string, flags=re.IGNORECASE)
    return re.sub(r"[\s_]+", " ", string).strip(" -")


@lru_cache(maxsize=4096)
def _char_to_latin1(char: str) -> str:
    """
    _char_to_latin1 - find the replacement for a single character outside of latin-1, see to_latin1

    Parameters
    ----------
    char : str, required, the character to replace

    Returns
    -------
    str, the closest ASCII equivalent (can be several characters), or "?" or "" if there isn't one
    """
    decomposed = unicodedata.normalize("NFKD", char)
    ascii_char = clean(decomposed, lower=False, normalize_whitespace=False)
    if ascii_char.isascii() and ascii_char:
        return ascii_char
    # mark lost letters, numbers, math and currency symbols; drop emoji and invisible characters
    category = unicodedata.category(char)
    return "?" if category[0] in "LN" or category in ("Sm", "Sc") else ""


def to_latin1(text: str) -> str:
    """
    to_latin1 - replace characters outside of latin-1 (all that the built-in PDF fonts can print) with their closest
            equivalent. Letters, numbers, math and currency symbols without one become "?". Other characters without one,
            such as emoji, invisible characters and some punctuation, are dropped.

    Parameters
    ----------
    text : str, required, input text

    Returns
    -------
    str, text that can be encoded as latin-1
    """
    text = unicodedata.normalize("NFC", text).translate(_LATIN1_SUBSTITUTES)
    return re.sub(r"[^\x00-\xff]", lambda m: _char_to_latin1(m.group()), text)


def fix_punct_spaces(string: str) -> str:
    """
    fix_punct_spaces - remove stray spaces before punctuation, and add missing ones between sentences. For example,
            "hello , there.General Kenobi" -> "hello, there. General Kenobi". Numbers, abbreviations and URLs are left alone.
            Also changes an underscore followed by a space to a hyphen ("a _ b" -> "a-b"), and strips underscores and
            whitespace from both ends.

    Parameters
    ----------
    string : str, required, input string to be corrected

    Returns
    -------
    str, corrected string
    """
    # "hello , there" / "what ? !" -> "hello, there" / "what?!"
    string = re.sub(
        r"[ \t]+([?!.,]+(?:[ \t]+[?!.,]+)*)(?=\s|$)",
        lambda m: re.sub(r"\s", "", m.group(1)),
        string,
    )
    # "hello ,there" -> "hello, there"
    string = re.sub(r"[ \t]+([?!,]+)(?=[^\W\d])", r"\1 ", string)
    # "hello.There" -> "hello. There"
    string = re.sub(r"(?<=[a-z][a-z])([?!.,]+)(?=[A-Z][a-z]+\b[^.])", r"\1 ", string)
    # "don ' t" -> "don't"
    string = re.sub(r"(?<=\w) ' (?=(?:s|t|d|m|re|ve|ll)\b)", "'", string)
    # 'said " hello " to' -> 'said "hello" to'
    string = re.sub(r"""(?<!\S)(["']) ([^"']+) \1(?=[\s?!.,]|$)""", r"\1\2\1", string)
    string = string.replace("- _", "-")
    string = string.replace("_ -", "-")
    string = string.replace(" _ ", "-")
    string = string.replace("_ ", "-")
    string = string.strip("_")
    return string.strip()


def dict_sort_by_keys(d: dict) -> dict:
    """
    dict_sort_by_keys - given a dictionary, sorts and returns the dictionary sorted by ascending keys

    Parameters
    ----------
    d : dict, required, input dictionary

    Returns
    -------
    dict, sorted dictionary
    """
    return {k: v for k, v in natsorted(d.items(), key=lambda item: item[0])}


def dict_sort_by_vals(d: dict) -> dict:
    """
    dict_sort_by_vals - given a dictionary, sorts and returns the dictionary sorted by ascending values

    Parameters
    ----------
    d : dict, required, input dictionary

    Returns
    -------
    dict, sorted dictionary
    """
    return {k: v for k, v in natsorted(d.items(), key=lambda item: item[1])}


def load_files_ext(
    target_dir: str | Path, ext: str, recursive: bool = False, verbose: bool = False
) -> list[Path]:
    """
    load_files_ext - finds all files with a given extension in a directory, optionally recursively.

    :param target_dir: Path to the files.
    :param ext: Extension of the files, not case sensitive. e.g. 'txt'
    :param recursive: If True, the function will recursively search for files.
    :param verbose: If True, prints the directory and extension before searching.

    :return: List of files, sorted by the first number found in the filename and then by path. Files without a number come last.
    """
    target_dir = Path(target_dir)
    ext = f".{ext.lstrip('.')}".lower()
    if verbose:
        print(f"Loading files from {target_dir} with extension {ext}")
    files = [
        file
        for file in target_dir.glob("**/*" if recursive else "*")
        if file.name.lower().endswith(ext) and file.is_file()
    ]

    def sort_key(file: Path) -> tuple[float, str]:
        """
        sort_key - sorts by the first number in the filename, then by path

        :param file: File to get the key for.

        :return: The first number (infinity if there isn't one), and the path as a string.
        """
        number = get_first_number(file.name)
        return float("inf") if number is None else number, str(file)

    return natsorted(files, key=sort_key)


def get_timestamp(detailed: bool = False) -> str:
    """
    get_timestamp - returns the current local date in string format, optionally with the time

    Parameters
    ----------
    detailed : bool, optional, default False, if True, returns a timestamp with the time, including seconds

    Returns
    -------
    str, the timestamp, for example "Oct-18-2022", or "2022-10-18_14-05-30" if detailed is True
    """
    if detailed:
        return datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    else:
        return datetime.now().strftime("%b-%d-%Y")


def create_folder(directory: str | Path) -> None:
    """
    create_folder - creates a directory and any missing parent directories. Does nothing if it already exists.

    Parameters
    ----------
    directory : str or pathlib.Path, required, the directory to create
    """
    os.makedirs(directory, exist_ok=True)


def corr(s: str) -> str:
    """
    corr - adds space between a period and a letter if there isn't one. For example, "hello.there" -> "hello. there"
            removes extra spaces. For example, "hello  there" -> "hello there"

    Parameters
    ----------
    s : str, required, input string

    Returns
    -------
    str, corrected string
    """
    return re.sub(r"\.(?=[^\W\d_])", ". ", re.sub(r" +", " ", s))


def cleantxt_wrap(ugly_text: str) -> str:
    """
    cleantxt_wrap - a wrapper for clean-text with options different than default. Converts text to its closest ASCII
            equivalent (emoji are kept, other characters without one are dropped), removes punctuation and line breaks, and
            replaces URLs, emails, phone numbers and currency symbols with "<URL>", "<EMAIL>", "<PHONE>" and "<CUR>".

    Parameters
    ----------
    ugly_text : str, required, the text to clean

    Returns
    -------
    str, the cleaned text on a single line
    """
    # https://pypi.org/project/clean-text/
    cleaned_text = clean(
        ugly_text,
        fix_unicode=True,  # fix various unicode errors
        to_ascii=True,  # transliterate to closest ASCII representation
        lower=False,  # lowercase text
        no_line_breaks=True,  # fully strip line breaks as opposed to only normalizing them
        no_urls=True,  # replace all URLs with a special token
        no_emails=True,  # replace all email addresses with a special token
        no_phone_numbers=True,  # replace all phone numbers with a special token
        no_numbers=False,  # replace all numbers with a special token
        no_digits=False,  # replace all digits with a special token
        no_currency_symbols=True,  # replace all currency symbols with a special token
        no_punct=True,  # remove punctuations
        replace_with_punct="",  # instead of removing punctuations you may replace them
        replace_with_url="<URL>",
        replace_with_email="<EMAIL>",
        replace_with_phone_number="<PHONE>",
        replace_with_number="<NUM>",
        replace_with_digit="0",
        replace_with_currency_symbol="<CUR>",
        lang="en",  # set to 'de' for German special handling
    )

    return cleaned_text


def cleantxt_summary(ugly_text: str, lang: str = "en") -> str:
    """
    cleantxt_summary - a wrapper for clean-text with options different than default. The same as cleantxt_wrap, except
            that it keeps punctuation and that the language can be set.

    Parameters
    ----------
    ugly_text : str, required, the text to clean
    lang : str, optional, language code of the text, default is "en". Some languages have special handling, for example
            "de" keeps German umlauts instead of changing "ü" to "u"

    Returns
    -------
    str, the cleaned text on a single line
    """
    # https://pypi.org/project/clean-text/
    cleaned_text = clean(
        ugly_text,
        fix_unicode=True,  # fix various unicode errors
        to_ascii=True,  # transliterate to closest ASCII representation
        lower=False,  # lowercase text
        no_line_breaks=True,  # fully strip line breaks as opposed to only normalizing them
        no_urls=True,  # replace all URLs with a special token
        no_emails=True,  # replace all email addresses with a special token
        no_phone_numbers=True,  # replace all phone numbers with a special token
        no_numbers=False,  # replace all numbers with a special token
        no_digits=False,  # replace all digits with a special token
        no_currency_symbols=True,  # replace all currency symbols with a special token
        no_punct=False,  # remove punctuations
        replace_with_punct="",  # instead of removing punctuations you may replace them
        replace_with_url="<URL>",
        replace_with_email="<EMAIL>",
        replace_with_phone_number="<PHONE>",
        replace_with_number="<NUM>",
        replace_with_digit="0",
        replace_with_currency_symbol="<CUR>",
        lang=lang,  # de
    )

    return cleaned_text


def beautify_filename(
    filename: str | Path,
    num_words: int = 20,
    start_reverse: bool = False,
    word_separator: str = "_",
    replace_underscores: bool = True,
) -> str:
    """
    beautify_filename - given a filename, returns a string with the first num_words words separated by word_separator.
            Words that are written together are split, for example "meetingnotes_march.txt" -> "meeting notes march"

    Parameters
    ----------
    filename : str or pathlib.Path, required, input filename. The directory and extension are ignored
    num_words : int, optional, number of words to include in the string, default is 20
    start_reverse : bool, optional, if True, takes the last num_words words instead of the first, default is False
    word_separator : str, optional, word separator, default is "_"
    replace_underscores : bool, optional, if True, replaces underscores in the result with spaces, including those from
            word_separator, default is True

    Returns
    -------
    str, the words separated by word_separator. Names that are only a number are returned unchanged, and names without any
            letters or digits that can be converted to ASCII give an empty string
    """

    current_name = Path(filename).stem
    if current_name.isnumeric():
        return current_name
    clean_name = cleantxt_wrap(current_name)
    file_words = wordninja.split(clean_name)
    # splits concatenated text into a list of words based on common word freq

    if num_words > len(file_words):
        t_file_words = file_words
    else:
        if start_reverse:
            t_file_words = file_words[len(file_words) - num_words :]
        else:
            t_file_words = file_words[:num_words]

    pretty_name = word_separator.join(t_file_words)  # see function argument
    pretty_name = pretty_name.replace("_", " ") if replace_underscores else pretty_name
    # NOTE IT DOES NOT RETURN THE EXTENSION
    return pretty_name.strip()


def simple_rename(
    filepath: str | Path,
    header: str = "",
    max_char_orig: int | None = None,
    target_ext: str = ".txt",
    no_ext: bool = False,
) -> str:
    """
    simple_rename - given a filepath, extracts the base name and adds a header, and returns a new file name with extension target_ext, without the directory. The extracted name is truncated to max_char_orig if specified. Does not rename the file itself.

    Parameters
    ----------
    filepath : str or pathlib.Path, required, input filepath
    header : str, optional, header to add to the file name, default is ""
    max_char_orig : int, optional, maximum number of characters to keep from the original name, default is None (no truncation)
    target_ext : str, optional, target extension, default is ".txt"
    no_ext : bool, optional, if True, returns the name without an extension, and adds the header without a "_" after it, default is False

    Returns
    -------
    str, new file name with extension target_ext (if no_ext is False)
    """
    _fp = Path(filepath)
    basename = _fp.stem
    max_char_orig = len(basename) if max_char_orig is None else max_char_orig
    target_ext = target_ext if target_ext.startswith(".") else f".{target_ext}"

    new_name = (
        f"{header}_{basename[:max_char_orig]}{target_ext}"
        if not no_ext
        else f"{header}{basename[:max_char_orig]}"
    )
    renamed = fix_punct_spaces(new_name)

    return renamed.strip()


def move2completed(
    from_dir: str | Path,
    filename: str,
    new_folder: str = "completed",
    verbose: bool = False,
) -> None:
    """
    move2completed moves a file from a directory to a new directory. Overwrites a file with the same name in the new
            directory. If the file can't be moved, prints an error instead of raising it.

    Parameters
    ----------
    from_dir : str or pathlib.Path, the directory to move the file from
    filename : str, the name of the file to move
    new_folder : str, optional, the name of the new directory to move the file to, defaults to "completed". Created inside from_dir if it doesn't exist
    verbose : bool, optional, whether to print the file moved, defaults to False
    """
    old_filepath = Path(from_dir) / filename
    new_filedirectory = Path(from_dir) / new_folder
    new_filedirectory.mkdir(parents=True, exist_ok=True)
    new_filepath = new_filedirectory / filename

    try:
        shutil.move(old_filepath, new_filepath)
    except OSError as e:
        print(f"ERROR! unable to move file to \n{new_filepath}: {e}")
        return
    if verbose:
        print(f"successfully moved the file {filename} to {new_filedirectory}")


def digest_txt_directory(
    src_dir: str | Path,
    identifer: str = "",
    verbose: bool = False,
    make_folder: bool = False,
) -> str:
    """
    digest_txt_directory - merge all text files together in a given directory

    Parameters
    ----------
    src_dir : str or pathlib.Path
        the directory to digest
    identifer : str
        the identifier to use for the digest file
    verbose : bool
        if true, prints out the digest file name
    make_folder : bool
        if true, creates a folder for the digest file

    Returns
    -------
    digest_file : str
        the path to the digest file
    """
    src_dir = Path(src_dir)
    digest_dir = src_dir / f"{identifer}_digest" if make_folder else src_dir
    digest_dir.mkdir(parents=True, exist_ok=True)
    digest_file_path = digest_dir / f"{identifer}_digest.txt"

    # list the sources first, so that the digest doesn't include itself
    sources = [f for f in load_files_ext(src_dir, "txt") if f != digest_file_path]
    with open(digest_file_path, "w", encoding="utf-8") as f:
        for source in sources:
            f.write(source.read_text(encoding="utf-8-sig", errors="cp1252_fallback"))
            f.write("\n\n")

    if verbose:
        print("created digest file at: \n", digest_file_path)

    return str(digest_file_path)


def chunks(lst: Sequence, n: int) -> Iterator[Sequence]:
    """
    Yield successive n-sized chunks from lst.

    Parameters
    ----------
    lst : Sequence, required, the list (or other sequence) to split
    n : int, required, the number of items per chunk, at least 1

    Yields
    ------
    Sequence, the next chunk, of the same type as lst. The last one is shorter if the items don't divide evenly
    """
    for i in range(0, len(lst), n):
        yield lst[i : i + n]


def create_kw_extractor(
    language: str = "en",
    max_ngram_size: int = 3,
    deduplication_algo: str = "seqm",
    windowSize: int = 10,
    numOfKeywords: int = 10,
    ddpt: float = 0.7,
) -> yake.KeywordExtractor:
    """
    creates a keyword extractor object

    :param language: language code of the text, e.g. "en"
    :param max_ngram_size: max ngram size
    :param deduplication_algo: deduplication algorithm, "seqm", "jaro" or "levs"
    :param windowSize: window size
    :param numOfKeywords: number of keywords
    :param ddpt: deduplication threshold, from 0 to 1. Keywords that are more similar than this to a better one are left out

    :return: keyword extractor object
    """
    assert ddpt >= 0 and ddpt <= 1, f"need 0<=ddpt<=1, got {ddpt}"
    return yake.KeywordExtractor(
        lan=language,
        n=max_ngram_size,
        dedup_lim=ddpt,
        dedup_func=deduplication_algo,
        window_size=windowSize,
        top=numOfKeywords,
        features=None,
    )


def find_text_keywords(
    body_text: str,
    yake_ex: yake.KeywordExtractor | None = None,
    return_list: bool = False,
    verbose: bool = False,
) -> str | list[str]:
    """
    find_text_keywords - find keywords in a text using YAKE

    Parameters
    ----------
    body_text : str, required, the text to find keywords in
    yake_ex : yake.KeywordExtractor, optional, keyword extractor object, default is None and will create a new one
    return_list : bool, optional, whether to return a list of keywords, default is False
    verbose : bool, optional, whether to print the keywords, default is False. Has no effect if return_list is True

    Returns
    -------
    keywords : str or list[str], the keywords found in the text, best first and numbered from 0. Either one string, for
            example "0 - data science, 1 - Kaggle", or a list with one string per keyword if return_list is True
    """
    yake_ex = yake_ex or create_kw_extractor()
    keywords = yake_ex.extract_keywords(body_text)
    kw_list = [f"{i} - {kw[0]}" for i, kw in enumerate(keywords)]
    if return_list:
        return kw_list
    kw_string = ", ".join(kw_list)
    if verbose:
        print(f"found {len(keywords)} keywords: \n{kw_string}")
    return kw_string


def print_api_info(verbose: bool = False) -> None:
    """
    print_api_info - prints possible word2vec models to load for paragraph splitting. Downloads the current list, or uses
            the one from the last download if there is no internet connection.

    Parameters
    ----------
    verbose : bool, optional, whether to print the details of each model instead of only its name, default is False
    """

    model_info = api.info()["models"]

    labels = list(model_info)
    print("Available word2vec models:")
    if verbose:
        pp.pprint(model_info)
        print("See https://github.com/piskvorky/gensim-data for more info")
    else:
        pp.pprint(labels)
