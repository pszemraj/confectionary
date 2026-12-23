"""
This module contains the class PDF. It is used to generate a PDF report from a list of entries.
"""

import math
import urllib.request
from pathlib import Path

from cleantext import clean
from fpdf import FPDF, TextStyle
from gensim.models import KeyedVectors

from confectionary.report_generation import load_word2vec_model, split_to_pars
from confectionary.utils import (
    find_text_keywords,
    fix_punct_spaces,
    get_timestamp,
    to_latin1,
)


class PDF(FPDF):
    """
    PDF - subclass of FPDF with a header and footer on each page, and methods to add titles, text, and chapters
    note, A4 dimensions in mm are: 210 wide x 297 long
    helpful doc: https://py-pdf.github.io/fpdf2/
    """

    def __init__(
        self,
        orientation: str = "P",
        unit: str = "mm",
        format: str = "A4",
        key_phrase: str = "text2pdf",
        is_ewriter: bool = False,
        bottom_margin: int = 10,
        split_paragraphs: bool = True,
        keywords_enabled: bool = True,
    ) -> None:
        """
        __init__ - initialize the PDF class

        :param str orientation: the orientation of the PDF default "P"
        :param str unit: the unit of the PDF default "mm"
        :param str format: the page format of the PDF default "A4"
        :param str key_phrase: the key phrase to be used in the footer, default "text2pdf"
        :param bool is_ewriter: if True, set margins large (narrow text columns), default False
        :param int bottom_margin: how far above the bottom edge of the page the footer starts (in mm), default 10
        :param bool split_paragraphs: if True, performs paragraph splitting from raw text, default True
        :param bool keywords_enabled: if True, performs keyword extraction from raw text, default True
        """
        super().__init__(orientation, unit, format)
        self.key_phrase = key_phrase
        self.is_ewriter = is_ewriter
        self.bottom_margin = bottom_margin
        self.split_paragraphs = split_paragraphs
        self.wrdvecs: KeyedVectors | None = None
        self.keywords_enabled = keywords_enabled
        self.toc_page = 1  # the page that the footers link to

    def normalize_text(self, text: str) -> str:
        """
        normalize_text - called by FPDF on all text it prints. The built-in fonts only cover latin-1, so replace
                        other characters instead of raising an exception.

        Parameters
        ----------
        text : str, the text to be printed

        Returns
        -------
        str, the text to print. Unchanged if the current font is a TrueType font
        """
        if not self.is_ttf_font:
            text = to_latin1(text)
        return super().normalize_text(text)

    def header(
        self,
        top_margin: int = 10,
        header_text: str = "",
        header_font_size: int = 8,
        header_font_style: str = "I",
    ) -> None:
        """
        header - add a header to the PDF

        Parameters
        ----------
        top_margin : int, optional, default 10, the top margin of the header
        header_text : str, optional, default "", the text to be displayed in the header
        header_font_size : int, optional, default 8, the font size of the header text
        header_font_style : str, optional, default "I", the font style of the header text
        """
        self.set_y(top_margin)  # set 1 CM from the top
        self.set_font("helvetica", header_font_style, header_font_size)
        self.set_text_color(0)  # the text on the previous page may have another color
        th = self.font_size  # Text height

        self.cell(
            0,
            h=th,
            text=f"{header_text} Created {get_timestamp()}".strip(),
            new_x="LMARGIN",
            new_y="NEXT",
            align="R",
        )

        # add a rectangular border based on margins
        x_margin_L = self.l_margin
        x_margin_R = self.r_margin
        y_margin_T = self.t_margin
        footer_location = th + self.bottom_margin  # where to end on bottom of page
        usable_x = self.w - x_margin_L - x_margin_R
        usable_y = self.h - footer_location - y_margin_T
        start_box = top_margin + th
        self.rect(x=x_margin_L, y=start_box, w=usable_x, h=usable_y, style="D")

    def footer(
        self,
        footer_text: str = "",
        footer_font_size: int = 8,
        footer_font_style: str = "I",
        text_color: int = 128,
    ) -> None:
        """
        footer - add a footer to the PDF

        Parameters
        ----------
        footer_text : str, optional, default "", the text to be displayed in the footer
        footer_font_size : int, optional, default 8, the font size of the footer text
        footer_font_style : str, optional, default "I", the font style of the footer text
        text_color : int, optional, default 128, the color of the footer text
        """
        # Position at 1 cm from bottom
        self.set_y(-self.bottom_margin)  # Position at 1 cm from bottom
        # helvetica italic 8
        self.set_font("helvetica", footer_font_style, footer_font_size)
        # Text color in gray
        self.set_text_color(text_color)
        # Text height
        th = self.font_size

        # set link to TOC
        TOC_link = self.add_link()
        self.set_link(TOC_link, page=self.toc_page)

        total_footer = f"{self.key_phrase} - Page {self.page_no()}"
        if footer_text:
            total_footer = f"{footer_text} - {total_footer}"
        self.cell(w=0, h=th, text=total_footer, link=TOC_link, align="R")

    def update_margins(self) -> None:
        """
        update_margins - update the margins of the PDF. The left and right margins are 10, or about a quarter of the
                        page width if is_ewriter is True. The top margin is 20, and the text ends 10 above the
                        footer (in mm by default)
        """
        if self.is_ewriter:
            print("EWriter mode - setting margins large")

            # narrow text column: about half of the page
            leftright_width = math.floor(self.w / 3) * 0.75
        else:
            leftright_width = 10
        self.set_margins(left=leftright_width, top=20)
        # end the text where the box around it ends, see header()
        self.set_auto_page_break(True, margin=self.bottom_margin + 10)

    def update_title_formats(
        self,
        font_family: str = "Helvetica",
        main_title_font_size: int = 24,
        main_title_font_style: str = "B",
        sub_title_font_size: int = 20,
        sub_title_font_style: str = "B",
        do_underline: bool = False,
    ) -> None:
        """
        update_title_formats - update the title formats of the PDF, based on assigned formats. Titles line up with the
                                current margins, so call this after update_margins()

        Parameters
        ----------
        font_family : str, optional, default "Helvetica", the font family of the title
        main_title_font_size : int, optional, default 24, the font size of the main title
        main_title_font_style : str, optional, default "B", the font style of the main title
        sub_title_font_size : int, optional, default 20, the font size of the sub title
        sub_title_font_style : str, optional, default "B", the font style of the sub title
        do_underline : bool, optional, default False, whether to underline the title
        """

        self.set_section_title_styles(
            # Level 0 titles:
            TextStyle(
                font_family=font_family,
                font_style=main_title_font_style,
                font_size_pt=main_title_font_size,
                color=0,  # black
                underline=do_underline,
                t_margin=10,
                l_margin=self.l_margin,
                b_margin=0,
            ),
            # Level 1 subtitles:
            TextStyle(
                font_family=font_family,
                font_style=sub_title_font_style,
                font_size_pt=sub_title_font_size,
                color=128,
                underline=do_underline,
                t_margin=10,
                l_margin=self.l_margin + 10,
                b_margin=5,
            ),
        )

    def init_word2vec(self, word2vec_model: str = "glove-wiki-gigaword-100") -> None:
        """
        init_word2vec - initialize the word2vec model. Does nothing if a model is already loaded, even if
                        word2vec_model names a different one

        Parameters
        ----------
        word2vec_model : str, optional, default "glove-wiki-gigaword-100", the word2vec model to use. loaded from gensim API,
                        unless it is the path to a saved .pkl file
        """
        if self.wrdvecs is None:
            self.wrdvecs = load_word2vec_model(word2vec_model=word2vec_model)

    def chapter_title(self, num: int, label: str) -> None:
        """
        chapter_title - add a chapter title to the PDF and its outline. Call update_title_formats() first, otherwise
                        the title is only in the outline and not on the page

        Parameters
        ----------
        num : int, the chapter number
        label : str, the chapter label
        """
        self.set_font("Helvetica", "B", 14)
        total_title = f"Chapter {num} - {label.replace('_', ' ').strip()}"
        self.start_section(total_title)
        self.ln(4)

    def _write_paragraphs(
        self, text: str, line_height: float, word2vec_model: str
    ) -> None:
        """
        _write_paragraphs - split text into paragraphs, and add them to the PDF

        Parameters
        ----------
        text : str, the text to be split and added
        line_height : float, the height of each line, in the unit of the PDF
        word2vec_model : str, the word2vec model to split with. Ignored if a model is already loaded
        """
        self.init_word2vec(word2vec_model=word2vec_model)
        for par in split_to_pars(text, wordvectors=self.wrdvecs):
            self.multi_cell(w=0, h=line_height, text=" " * 8 + par.strip())
            self.ln()

    def _write_chapter_body(
        self,
        text: str,
        line_height: float,
        word2vec_model: str,
        keyword_threshold: int,
    ) -> None:
        """
        _write_chapter_body - add the text of a chapter to the PDF in the current font, followed by its keywords

        Parameters
        ----------
        text : str, the text of the chapter
        line_height : float, the height of each line, in the unit of the PDF
        word2vec_model : str, the word2vec model to use. Only needed if self.split_paragraphs is True
        keyword_threshold : int, keywords are only added to texts with more characters than this
        """
        if self.split_paragraphs:
            self._write_paragraphs(text, line_height, word2vec_model)
        else:
            # "keep all text as one blob"
            self.multi_cell(w=0, h=line_height, text=text)
            self.ln()

        if len(text) > keyword_threshold and self.keywords_enabled:
            # add keywords generated by YAKE
            self.generic_text(f"KeyWords:\n\t{find_text_keywords(text)}")
            self.ln()

        self.ln()
        # Mention in italics
        self.set_font("", "I")
        self.cell(0, line_height, "(end of excerpt)")

    def chapter_body_filepath(
        self,
        filepath: str | Path,
        collapse_source_newlines: bool = True,
        verbose: bool = False,
        std_font: int = 14,
        word2vec_model: str = "glove-wiki-gigaword-100",
        keyword_threshold: int = 1500,
    ) -> None:
        """
        chapter_body_filepath - read in a file and add to the PDF as a chapter

        Parameters
        ----------
        filepath : str or pathlib.Path, filepath to the file to be added to the PDF
        collapse_source_newlines : bool, optional, by default True, replace the line breaks in the file with spaces
        verbose : bool, optional, by default False, print the value of collapse_source_newlines
        std_font : int, optional, by default 14, the font size of the text
        word2vec_model : str, optional, default "glove-wiki-gigaword-100", the word2vec model to use. loaded from gensim API.
        keyword_threshold : int, optional, default 1500, the threshold in chars for adding keywords to the PDF
        """

        with open(filepath, encoding="utf-8-sig", errors="cp1252_fallback") as f:
            text = clean(f.read(), lower=False, to_ascii=False)  # Read text file
        # strip newlines
        if verbose:
            print(
                f"Stripping newlines from {filepath} is set to {collapse_source_newlines}"
            )
        text = " ".join(text.splitlines()) if collapse_source_newlines else text
        text = fix_punct_spaces(text)
        # Times for reading
        self.set_font("Times", "", std_font)
        self._write_chapter_body(
            text,
            # Text height. Add some millimeters for legibility
            line_height=self.font_size + 0.75,
            word2vec_model=word2vec_model,
            keyword_threshold=keyword_threshold,
        )

    def chapter_body_fromURL(
        self,
        aURL: str,
        word2vec_model: str = "glove-wiki-gigaword-100",
        keyword_threshold: int = 1500,
    ) -> None:
        """
        chapter_body_fromURL - read in a URL and add to the PDF as a chapter

        Parameters
        ----------
        aURL : str, the URL to be added to the PDF. Should be plain text, HTML tags are not removed
        word2vec_model : str, optional, default "glove-wiki-gigaword-100", the word2vec model to use. loaded from gensim API.
        keyword_threshold : int, optional, default 1500, the threshold in chars for adding keywords to the PDF
        """

        with urllib.request.urlopen(aURL, timeout=30) as response:
            text = response.read().decode("utf-8-sig", errors="cp1252_fallback")
        self.set_font("Times", "", 10)
        self._write_chapter_body(
            text,
            line_height=self.font_size,
            word2vec_model=word2vec_model,
            keyword_threshold=keyword_threshold,
        )

    def print_chapter(
        self,
        filepath: str | Path,
        num: int,
        title: str = "",
        word2vec_model: str = "glove-wiki-gigaword-100",
        new_page: bool = True,
    ) -> None:
        """
        print_chapter is a wrapper for chapter_body_filepath that takes a filepath, title, and number, and prints the chapter

        :param filepath: filepath to text file to be added to the PDF
        :param num: chapter number
        :param title: chapter title, optional, default ""
        :param word2vec_model: word2vec model to use if splitting paragraphs, default is "glove-wiki-gigaword-100"
        :param new_page: whether to start the chapter on a new page, default is True

        :return: None
        """
        if new_page:
            self.add_page()
        self.chapter_title(num, title)
        self.chapter_body_filepath(
            filepath,
            word2vec_model=word2vec_model,
        )

    def print_chapter_URL(
        self,
        theURL: str,
        num: int,
        title: str = "",
        word2vec_model: str = "glove-wiki-gigaword-100",
    ) -> None:
        """
        print_chapter_URL is a wrapper for chapter_body_fromURL that takes a URL, title, and number, and prints the chapter from the URL

        Parameters
        ----------
        theURL : str, URL
        num : int, chapter number, starting at 1
        title : str, optional, title of chapter
        word2vec_model : str, optional, word2vec model to use, by default "glove-wiki-gigaword-100"
        """
        self.add_page()
        self.chapter_title(num, title)
        self.chapter_body_fromURL(
            theURL,
            word2vec_model=word2vec_model,
        )

    def figure_title(self, title: str) -> None:
        """
        figure_title - add a figure title to the PDF

        Parameters
        ----------
        title : str, the title to be written
        """
        self.set_font("helvetica", "B", 14)
        th = self.font_size  # Text height
        self.multi_cell(
            w=0, h=th, text=title, border="B", new_x="LMARGIN", new_y="NEXT", align="L"
        )
        self.ln()  # Line break

    def write_big_title(
        self, a_title: str, font_size: int = 24, font_style: str = "B"
    ) -> None:
        """
        write_big_title - write a big title to the PDF, typically the title of the document.

        Parameters
        ----------
        a_title : str, the title to be written
        font_size : int, optional, by default 24, the font size to be used
        font_style : str, optional, by default "B", the font style to be used
        """

        self.set_font("Helvetica", font_style, font_size)
        th = self.font_size  # Text height
        self.multi_cell(
            w=0,
            h=th,
            text=a_title,
            border="B",
            new_x="LMARGIN",
            new_y="NEXT",
            align="C",
        )
        self.ln()

    def generic_text(
        self,
        the_text: str,
        the_size: int = 12,
        split_paragraphs: bool = False,
        word2vec_model: str = "glove-wiki-gigaword-100",
    ) -> None:
        """
        generic_text - write a generic text to the PDF

        Parameters
        ----------
        the_text : str, the text to be written
        the_size : int, optional, by default 12, the font size to be used
        split_paragraphs : bool, optional, by default False, split the text into paragraphs
        word2vec_model : str, optional, by default "glove-wiki-gigaword-100", the word2vec model to be used

        """
        self.set_font("Times", "", the_size)
        th = self.font_size
        if split_paragraphs:
            self._write_paragraphs(the_text, th, word2vec_model)
        else:
            self.multi_cell(
                w=0, h=th, text=the_text, new_x="LMARGIN", new_y="NEXT", align="L"
            )

    def comment_text(
        self, the_text: str, the_size: int = 12, preamble: str = "PLEASE NOTE: "
    ) -> None:
        """
        comment_text adds a comment to the pdf, in bold brown Courier. The text color is black afterwards.

        Parameters
        ----------
        the_text : str, the text to be added
        the_size : int, optional, the font size of the text. The default is 12.
        preamble : str, optional, the text to be added before the comment. The default is "PLEASE NOTE: ".
        """
        self.set_font("Courier", size=int(the_size), style="B")
        self.set_text_color(r=153, g=76, b=0)
        # Text height
        th = self.font_size
        self.multi_cell(
            w=0,
            h=th,
            text=preamble + the_text,
            new_x="LMARGIN",
            new_y="NEXT",
            align="L",
        )
        self.set_text_color(r=0, g=0, b=0)
