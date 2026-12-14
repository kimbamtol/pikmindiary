"""회원이 가려둔 말이 든 글을 목록과 지도에서 뺀다.

왜 만들었나
-----------
2026-12 에 「특정 회원이 꾸준히 올리는 특정 소재가 불편한데 거를 방법이 없다」는
건의가 두 번 들어왔다 (건의 #24, #31). 운영자가 글을 내리는 것으로 그때그때
막을 수는 있지만, 보는 사람마다 불편한 소재가 다르다. 각자 가리게 한다.

어디에 거나
-----------
목록(coordinate_list)과 지도(map_view)에만 건다. 일부러 안 거는 자리가 있다.

* 글쓰기의 「가까운 글」(nearby_coordinates) - 중복 글을 막으려고 300m 안을
  보여주는 자리다. 가려버리면 안 보이니까 또 올리게 되고 중복이 늘어난다.
  가리기 때문에 데이터가 나빠지면 안 된다.
* 내 북마크, 내 글 - 내가 담아둔 건 보여야 한다.
* 글 상세 - 주소로 바로 들어온 사람을 막을 이유가 없다.

무엇을 훑나
-----------
검색창이 보는 곳과 **똑같이** 제목·엽서이름·설명·작성자 닉네임 네 칸을 본다.
검색은 닉네임으로 찾아지는데 가리기는 안 된다면, 「닉네임으로 검색해서 거르면
되겠지」 하고 넣어둔 사람이 그대로 보게 된다. 넣었는데 안 걸리는 게 제일 나쁘다.
"""
from django.db.models import Q


def hidden_words_of(request):
    """이 요청을 보낸 사람이 가려둔 말. 회원이 아니면 빈 목록."""
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return []
    getter = getattr(user, 'hidden_word_list', None)
    return getter() if callable(getter) else []


def hidden_q(words):
    """가릴 말이 하나라도 든 글을 고르는 조건"""
    cond = Q()
    for word in words:
        cond |= (
            Q(title__icontains=word)
            | Q(postcard_name__icontains=word)
            | Q(description__icontains=word)
            | Q(author__nickname__icontains=word)
        )
    return cond


def exclude_hidden(queryset, words):
    """가릴 말이 든 글을 뺀다. 가릴 말이 없으면 쿼리를 건드리지 않는다."""
    if not words:
        return queryset
    return queryset.exclude(hidden_q(words))


def count_for_word(word):
    """이 말을 넣으면 지금 몇 건이 가려지는지.

    말을 등록하는 자리에서 바로 보여준다. 0건이면 0건이라고 말해줘야 한다.
    걸리는 줄 알고 안심하다가 그대로 보게 되는 게 제일 나쁜 결말이다.
    """
    from .models import Coordinate
    word = (word or '').strip()
    if not word:
        return 0
    return Coordinate.objects.filter(
        hidden_q([word]), status=Coordinate.Status.APPROVED
    ).count()
