"""SkillTagger: bpt-ийн MemeGPT-ийг encoder болгосон хувилбар. Causal mask-ийг авч хаяад padding mask нэмж, lm_head-ийг tag head-ээр сольсон."""

import torch
import torch.nn as nn
import torch.nn.functional as F


class Head(nn.Module):

    def __init__(self, n_embd, head_size, dropout):
        super().__init__()
        self.key = nn.Linear(n_embd, head_size, bias=False)
        self.query = nn.Linear(n_embd, head_size, bias=False)
        self.value = nn.Linear(n_embd, head_size, bias=False)
        self.dropout = nn.Dropout(dropout)

    def forward(self, x, pad_mask):
        k, q, v = self.key(x), self.query(x), self.value(x)
        weights = q @ k.transpose(-2, -1) * k.shape[-1] ** -0.5
        # MemeGPT-д энд tril (ирээдүйг харахгүй) mask байсан. Encoder 2 талаа хардаг тул зөвхөн padding-ийг хаана.
        weights = weights.masked_fill(pad_mask[:, None, :] == 0, float("-inf"))
        weights = self.dropout(F.softmax(weights, dim=-1))
        return weights @ v


class MultiHeadAttention(nn.Module):

    def __init__(self, n_embd, num_heads, dropout):
        super().__init__()
        assert n_embd % num_heads == 0
        self.heads = nn.ModuleList([Head(n_embd, n_embd // num_heads, dropout) for _ in range(num_heads)])
        self.proj = nn.Linear(n_embd, n_embd)
        self.dropout = nn.Dropout(dropout)

    def forward(self, x, pad_mask):
        out = torch.cat([h(x, pad_mask) for h in self.heads], dim=-1)
        return self.dropout(self.proj(out))


class FeedForward(nn.Module):

    def __init__(self, n_embd, dropout):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(n_embd, 4 * n_embd),
            nn.GELU(),
            nn.Linear(4 * n_embd, n_embd),
            nn.Dropout(dropout),
        )

    def forward(self, x):
        return self.net(x)


class Block(nn.Module):

    def __init__(self, n_embd, num_heads, dropout):
        super().__init__()
        self.sa = MultiHeadAttention(n_embd, num_heads, dropout)
        self.ffwd = FeedForward(n_embd, dropout)
        self.ln1 = nn.LayerNorm(n_embd)
        self.ln2 = nn.LayerNorm(n_embd)

    def forward(self, x, pad_mask):
        x = x + self.sa(self.ln1(x), pad_mask)
        x = x + self.ffwd(self.ln2(x))
        return x


class SkillTagger(nn.Module):

    def __init__(self, vocab_size, num_tags, n_embd=128, num_heads=4, n_layer=4, block_size=192, dropout=0.1):
        super().__init__()
        self.block_size = block_size
        self.token_embedding_table = nn.Embedding(vocab_size, n_embd)
        self.position_embedding_table = nn.Embedding(block_size, n_embd)
        # nn.Sequential нь mask дамжуулж чадахгүй тул ModuleList ашиглана
        self.blocks = nn.ModuleList([Block(n_embd, num_heads, dropout) for _ in range(n_layer)])
        self.ln_f = nn.LayerNorm(n_embd)
        # MemeGPT: Linear(n_embd, vocab_size), дараагийн token. Энд: Linear(n_embd, num_tags), token бүрийн tag.
        self.tag_head = nn.Linear(n_embd, num_tags)
        self.apply(self._init_weights)

    def _init_weights(self, module):
        if isinstance(module, (nn.Linear, nn.Embedding)):
            nn.init.normal_(module.weight, mean=0.0, std=0.02)
            if isinstance(module, nn.Linear) and module.bias is not None:
                nn.init.zeros_(module.bias)

    def forward(self, idx, pad_mask, targets=None):
        B, T = idx.shape
        assert T <= self.block_size
        x = self.token_embedding_table(idx) + self.position_embedding_table(torch.arange(T, device=idx.device))
        for block in self.blocks:
            x = block(x, pad_mask)
        logits = self.tag_head(self.ln_f(x))

        loss = None
        if targets is not None:
            loss = F.cross_entropy(
                logits.reshape(B * T, -1),
                targets.reshape(B * T),
                ignore_index=-100,  # padding болон 2 дахь, 3 дахь subtoken-д loss тооцохгүй
            )
        return logits, loss


if __name__ == "__main__":
    model = SkillTagger(vocab_size=1500, num_tags=3)
    x = torch.randint(0, 1500, (2, 20))
    mask = torch.ones(2, 20, dtype=torch.long)
    mask[1, 12:] = 0
    logits, _ = model(x, mask)
    print("Logits:", logits.shape, "| Parameters:", sum(p.numel() for p in model.parameters()))
