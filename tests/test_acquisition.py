from email.message import Message
import json
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError

from careerops.acquisition import fetch, qualified_feed, FeedUnavailable, MAX_BYTES
from careerops.discovery import Board

BOARD=Board("greenhouse","fictional","Fictional Co",("boards.greenhouse.io",))
ROW={"id":123,"title":"Junior DevOps Engineer","absolute_url":"https://boards.greenhouse.io/fictional/jobs/123","location":{"name":"Paris"},"content":"Linux"}

class Response:
    def __init__(self,body=None,url=None,status=200,content_type="application/json"):
        self.body=body if body is not None else json.dumps({"jobs":[ROW]}).encode()
        self.status=status
        self.url=url or BOARD.feed_url
        self.headers=Message()
        self.headers["Content-Type"]=content_type
    def geturl(self): return self.url
    def read(self,n): return self.body[:n]
    def __enter__(self): return self
    def __exit__(self,*args): return False

class AcquisitionTests(unittest.TestCase):
    def test_explicit_approval(self):
        transport=Mock()
        with self.assertRaises(PermissionError): fetch(BOARD,approved_boards=(),transport=transport)
        transport.assert_not_called()
    def test_read_only_request(self):
        transport=Mock(return_value=Response())
        out=qualified_feed(BOARD,{"target_roles":["DevOps"],"skills":["Linux"]},approved_boards=(BOARD,),transport=transport)
        request=transport.call_args.args[0]
        self.assertEqual(request.get_method(),"GET")
        self.assertEqual(request.full_url,BOARD.feed_url)
        self.assertIsNone(request.data)
        self.assertIsNone(request.get_header("Authorization"))
        self.assertEqual(transport.call_args.kwargs["timeout"],10)
        self.assertEqual(out[0][0].external_id,"123")
        self.assertEqual(out[0][1].decision,"priority")
    def test_failures_never_empty_success(self):
        for response in (Response(url="https://evil.example/"),Response(status=302),Response(content_type="text/html"),Response(body=b"x"*(MAX_BYTES+1)),Response(body=b"{}")):
            with self.subTest(response=response):
                with self.assertRaises(FeedUnavailable): fetch(BOARD,approved_boards=(BOARD,),transport=Mock(return_value=response))
        transport=Mock(side_effect=HTTPError(BOARD.feed_url,429,"rate limited",{},None))
        with self.assertRaisesRegex(FeedUnavailable,"429"): fetch(BOARD,approved_boards=(BOARD,),transport=transport)
        transport.assert_called_once()
