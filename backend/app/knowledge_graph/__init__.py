"""M4.4 Knowledge Brain Engine。

分层：normalizer / deduplicator / builder / validator → repository(PG) → service。
模型只提建议；Python 校验；Repository 落库；事务保证原子。
"""
