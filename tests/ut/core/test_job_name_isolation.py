# SPDX-License-Identifier: Apache-2.0
from tests.ut.base import TestBase
from vllm_ascend.core.batch_job_aware_scheduler import JobNameParser


class TestParserIsolation(TestBase):
    def test_cache_lifetime_is_per_scheduler(self):
        first, second = JobNameParser(), JobNameParser()
        request = "r#job_name[batch]#"
        first.parse(request)
        second.parse(request)
        first.clear()
        self.assertNotIn(request, first._cache)
        self.assertEqual(second._cache[request], "batch")
