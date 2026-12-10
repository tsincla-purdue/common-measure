import html
from functools import partial

from django.conf import settings
from django.core.exceptions import SuspiciousOperation
from django.http import HttpResponse
from django.http.multipartparser import MultiPartParser
from django.utils.datastructures import ImmutableList

from .files import safe_relative_path


class DepositParser(MultiPartParser):
    def sanitize_file_name(self, filename):
        if not safe_relative_path(html.unescape(filename)):
            raise SuspiciousOperation("Unsafe multipart filename.")
        return super().sanitize_file_name(filename)


def parse_deposit(request, meta, stream):
    request.upload_handlers = ImmutableList(
        request.upload_handlers, warning="Upload handlers cannot change after parsing."
    )
    return DepositParser(meta, stream, request.upload_handlers, request.encoding).parse()


class RequestBoundary:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == "POST":
            try:
                size = int(request.META.get("CONTENT_LENGTH") or "0")
            except ValueError:
                return HttpResponse("Invalid request length.", status=400)
            if not 0 <= size <= settings.CM_MAX_REQUEST_BYTES:
                return HttpResponse("Submission exceeds the request limit.", status=413)
            if request.content_type == "multipart/form-data":
                request.parse_file_upload = partial(parse_deposit, request)
        response = self.get_response(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "font-src 'self'; img-src 'self'; object-src 'none'; base-uri 'none'; "
            "form-action 'self'; frame-ancestors 'none'"
        )
        return response
