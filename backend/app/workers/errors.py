"""可重试错误：handler 抛出后，任务会按退避策略重新入队。"""


class RetryableError(Exception):
    """临时性失败（网络抖动、限流等），允许自动重试。"""
