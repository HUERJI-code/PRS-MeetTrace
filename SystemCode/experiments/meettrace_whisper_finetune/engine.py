"""Token-weighted update boundaries; usable with a scalar synthetic test backend."""
import math
import random
import time
from meettrace_backend.pipeline.contracts import Cancelled
from meettrace_data.io import DataError


class UnsafeStepError(RuntimeError):
    """Optimizer may have partially written parameters; retain older durable state."""


def permutation(count, seed, epoch):
    result = list(range(count))
    random.Random(seed + epoch).shuffle(result)
    return result


def learning_rate(config, update, maximum):
    if not 1 <= update <= maximum:
        raise DataError('optimizer update outside schedule')
    if update <= config.warmup_updates:
        return config.learning_rate * update / config.warmup_updates
    return config.learning_rate * max(0, maximum - update) / (maximum - config.warmup_updates)


def train_epoch(state, backend, config, context, save, log):
    """Backend.backward returns (SUM of valid-token CE, count), not batch mean.

    All groups, including partial final groups, divide accumulated gradients by
    their actual non--100 token count exactly once, then clip and step once.
    A failed optimizer step is not checkpointed as if it were committed.
    """
    order = state['permutation']
    maximum = config.epochs * math.ceil(len(order) / (config.batch_size * config.accumulation))
    while state['cursor'] < len(order):
        try:
            context.check()
        except BaseException:
            state['rng'] = backend.capture_rng()
            save(state)
            raise
        start = state['cursor']
        group = order[start:start + config.batch_size * config.accumulation]
        rng = backend.capture_rng()
        backend.zero_grad()
        token_count, loss_sum = 0, 0.0
        try:
            for i in range(0, len(group), config.batch_size):
                context.check()
                loss, count = backend.backward(group[i:i + config.batch_size])
                if type(count) is not int or count <= 0 or not math.isfinite(loss):
                    raise DataError('nonfinite loss or empty supervision')
                token_count += count
                loss_sum += loss
                context.check()
            backend.normalize_gradients(token_count)
            norm = backend.clip_gradients(config.max_grad_norm)
            if not math.isfinite(norm):
                raise DataError('nonfinite gradient')
            context.check()
        except BaseException:
            backend.zero_grad()
            backend.restore_rng(rng)
            # Weights and optimizer have not changed; cursor remains group start.
            state['rng'] = backend.capture_rng()
            save(state)
            raise
        update = state['updates'] + 1
        lr = learning_rate(config, update, maximum)
        # A failure here may leave partial parameter writes. Never publish it.
        try:
            backend.step(lr)
        except BaseException as exc:
            raise UnsafeStepError('optimizer failed; current weights must not be checkpointed') from exc
        state.update(cursor=start + len(group), updates=update, rng=backend.capture_rng(),
            epoch_loss_sum=state.get('epoch_loss_sum', 0.0) + loss_sum,
            epoch_valid_tokens=state.get('epoch_valid_tokens', 0) + token_count)
        record = {'epoch': state['epoch'] + 1, 'update': update, 'examples': len(group),
                  'sample_indices': list(group),
                  'valid_tokens': token_count, 'loss_sum': loss_sum,
                  'token_mean_loss': loss_sum / token_count, 'grad_norm': norm, 'learning_rate': lr}
        log(record)
        if update % config.checkpoint_every == 0:
            save(state)
    state['phase'] = 'evaluate'
    state['rng'] = backend.capture_rng()
    return save(state)


def choose_checkpoint(best, candidate):
    if candidate['reference_words'] != best['reference_words']:
        raise DataError('dev reference denominator changed')
    return candidate if candidate['errors'] < best['errors'] else best


class TorchBackend:
    def __init__(self, model, optimizer, plan, cache):
        import torch
        self.torch, self.model, self.optimizer = torch, model, optimizer
        self.plan, self.cache = plan, cache
        from .data import validate_cache
        self.cache_manifest = validate_cache(plan, cache)
        self.parameters = [p for p in model.parameters() if p.requires_grad]

    def zero_grad(self):
        self.optimizer.zero_grad(set_to_none=True)

    def capture_rng(self):
        from .state import capture_rng
        return capture_rng()

    def restore_rng(self, state):
        from .state import restore_rng
        restore_rng(state)

    def backward(self, indices):
        from .data import load_batch
        batch = load_batch(self.plan, indices, self.cache, self.cache_manifest)
        torch = self.torch
        labels = torch.from_numpy(batch['labels']).to('cuda:0')
        count = int((labels != -100).sum().item())
        with torch.amp.autocast('cuda', dtype=torch.bfloat16):
            enabled, dtype = torch.is_autocast_enabled('cuda'), torch.get_autocast_dtype('cuda')
            if not enabled or dtype != torch.bfloat16:
                raise DataError('effective autocast differs from frozen BF16 config')
            output = self.model(input_features=torch.from_numpy(batch['features']).to('cuda:0'),
                attention_mask=torch.from_numpy(batch['attention_mask']).to('cuda:0'),
                labels=labels, use_cache=False)
            total = output.loss * count
            self.precision_observation = {'autocast_enabled': enabled, 'autocast_dtype': str(dtype),
                'loss_dtype': str(output.loss.dtype), 'parameter_dtype': str(self.parameters[0].dtype)}
        value = float(total.detach().float().item())
        if not math.isfinite(value):
            raise DataError('nonfinite loss')
        total.backward()
        return value, count

    def normalize_gradients(self, count):
        for p in self.parameters:
            if p.grad is not None:
                p.grad.div_(count)

    def clip_gradients(self, limit):
        return float(self.torch.nn.utils.clip_grad_norm_(self.parameters, limit, error_if_nonfinite=True, foreach=False).item())

    def step(self, lr):
        for group in self.optimizer.param_groups:
            group['lr'] = lr
        self.optimizer.step()
        if any(not bool(self.torch.isfinite(p).all().item()) for p in self.parameters):
            raise DataError('optimizer produced nonfinite parameters')
