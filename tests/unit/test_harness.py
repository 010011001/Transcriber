def test_fake_redis_roundtrips(fake_redis):
    fake_redis.sadd("queue:inflight", "abc")
    assert fake_redis.scard("queue:inflight") == 1
    fake_redis.srem("queue:inflight", "abc")
    assert fake_redis.scard("queue:inflight") == 0
