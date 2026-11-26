from datetime import date
from ipaddress import ip_address
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator


class SearchModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Query = Annotated[str, StringConstraints(min_length=1, max_length=128)]
Domain = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*$")]
Language = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]+)*$")]
Word = Annotated[str, StringConstraints(pattern=r'^[^\s"-][^\s"]*$')]
Phrase = Annotated[str, StringConstraints(min_length=1, pattern=r'^[^"\r\n]+$')]


class SearchOptions(SearchModel):
    query: Query | None = None
    count: int | None = Field(default=None, ge=1, le=50, strict=True)
    ori_question: Query | None = None
    localization: str | None = None
    need_content: bool | None = Field(default=None, strict=True)
    after: date | None = None
    before: date | None = None
    sites: list[Domain] = Field(default_factory=list)
    exclude_sites: list[Domain] = Field(default_factory=list)
    languages: list[Language] = Field(default_factory=list)
    exclude_words: list[Word] = Field(default_factory=list)
    exact_phrases: list[Phrase] = Field(default_factory=list)
    exclude_phrases: list[Phrase] = Field(default_factory=list)

    @field_validator("localization")
    @classmethod
    def valid_ip(cls, value: str | None):
        if value:
            ip_address(value)
        return value

    @model_validator(mode="after")
    def valid_dates(self):
        if self.after and self.before and self.after >= self.before:
            raise ValueError("after 必须早于 before")
        return self

    def operators(self):
        return " ".join(filter(None, [
            " OR ".join(f"site:{s}" for s in self.sites),
            *(f"-site:{s}" for s in self.exclude_sites),
            *(f'"{p}"' for p in self.exact_phrases),
            *(f'-"{p}"' for p in self.exclude_phrases),
            *(f"-{w}" for w in self.exclude_words),
            f"lang:{','.join(self.languages)}" if self.languages else "",
            f"after:{self.after}" if self.after else "",
            f"before:{self.before}" if self.before else "",
        ]))


class SearchBody(SearchModel):
    question: str = Field(min_length=1, max_length=4000)
    options: SearchOptions = Field(default_factory=SearchOptions)

    @model_validator(mode="after")
    def fits_query(self):
        if len(f"{self.options.query or 'x'} {self.options.operators()}".strip()) > 128:
            raise ValueError("搜索词和筛选条件合计不能超过 128 个字符")
        return self


class Selection(SearchModel):
    result_ids: list[Annotated[int, Field(ge=1, strict=True)]] = Field(min_length=1)

    @field_validator("result_ids")
    @classmethod
    def unique_ids(cls, value: list[int]):
        if len(set(value)) != len(value):
            raise ValueError("结果编号不能重复")
        return value


class Favorite(SearchModel):
    favorite: bool = Field(strict=True)
