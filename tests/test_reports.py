"""신고 처리 - 운영자가 누를 수 있는 세 가지

조치가 두 가지(숨김/기각)뿐이던 때는 「신고는 맞는데 글을 지울 일은 아닌」
건들이 어느 버튼에도 맞지 않아서 그냥 쌓였다. 2026-12-07 에 대기 4건 중
3건이 그런 것이었고 가장 오래된 건 10개월째였다.

  - 분류를 버섯으로 바꿔달라   -> 바꿔주고 신고는 닫는다. 글은 지울 일이 아니다
  - 없어졌다                   -> 없어짐 표시를 하고 신고는 닫는다
  - 중복이다                   -> 판단해서 둘 중 하나를 숨기거나, 그냥 닫는다

그래서 close 를 넣었다. 그리고 「숨김」은 지우는 게 아니다. REJECTED 는
목록에서만 빠지고 작성자와 운영자에게는 남아서 되돌릴 수 있다.
"""
from django.urls import reverse

from apps.comments.models import Comment
from apps.coordinates.models import Coordinate
from apps.reports.models import Report

from .base import BaseTest


class 신고처리(BaseTest):
    def setUp(self):
        super().setUp()
        self.staff = self.make_user(nickname='운영자', is_staff=True)
        self.owner = self.make_user(nickname='글쓴이')
        self.coord = self.make_coord(author=self.owner, title='신고당한 글')
        self.report = Report.objects.create(
            reporter=self.make_user(nickname='신고한사람'),
            coordinate=self.coord,
            reason=Report.Reason.WRONG_INFO,
            detail='버섯으로 바꿔주세요',
        )
        self.url = reverse('admin_panel:resolve_report', args=[self.report.pk])

    def 누른다(self, action, **kw):
        self.login(self.staff)
        return self.client.post(self.url, {'action': action, **kw})

    # ---------- 세 가지 조치 ----------

    def test_글은_그대로_두고_닫는다(self):
        """신고는 맞지만 글을 지울 일은 아닐 때."""
        self.누른다('close', admin_note='분류를 버섯으로 고쳐뒀다')

        self.report.refresh_from_db()
        self.coord.refresh_from_db()
        self.assertEqual(self.report.status, Report.Status.RESOLVED)
        self.assertEqual(self.coord.status, Coordinate.Status.APPROVED,
                         '글은 건드리지 않아야 한다')
        self.assertEqual(self.report.admin_note, '분류를 버섯으로 고쳐뒀다')
        self.assertEqual(self.report.resolved_by, self.staff)
        self.assertIsNotNone(self.report.resolved_at)

    def test_신고를_받아들이면_글이_숨는다(self):
        self.누른다('resolve')

        self.report.refresh_from_db()
        self.coord.refresh_from_db()
        self.assertEqual(self.report.status, Report.Status.RESOLVED)
        self.assertEqual(self.coord.status, Coordinate.Status.REJECTED)

    def test_기각하면_글이_그대로다(self):
        self.누른다('dismiss')

        self.report.refresh_from_db()
        self.coord.refresh_from_db()
        self.assertEqual(self.report.status, Report.Status.DISMISSED)
        self.assertEqual(self.coord.status, Coordinate.Status.APPROVED)

    def test_닫기와_기각은_다르게_남는다(self):
        """같은 「글 안 지움」이지만 기록이 달라야 한다.

        기각은 신고가 틀렸다는 뜻이다. 맞는 신고를 기각으로 적으면
        제보해준 사람의 기록이 틀리게 남는다.
        """
        두번째 = Report.objects.create(
            reporter=self.make_user(nickname='또신고한사람'),
            coordinate=self.coord,
            reason=Report.Reason.OTHER,
            detail='중복이에요',
        )
        self.누른다('close')
        self.client.post(reverse('admin_panel:resolve_report', args=[두번째.pk]),
                         {'action': 'dismiss'})

        self.report.refresh_from_db()
        두번째.refresh_from_db()
        self.assertEqual(self.report.status, Report.Status.RESOLVED)
        self.assertEqual(두번째.status, Report.Status.DISMISSED)

    def test_메모만_남기면_대기_그대로다(self):
        """신고자에게 되물어보고 답을 기다리는 동안 쓴다.

        이게 없으면 「물어보고 기다리는 중」이 손도 안 댄 건과 구별이 안 돼서
        또 잊힌다. 실제로 10개월 묵은 건이 그랬다.
        """
        self.누른다('note', admin_note='신고자에게 무슨 권리인지 물어봤다. 답 기다리는 중')

        self.report.refresh_from_db()
        self.coord.refresh_from_db()
        self.assertEqual(self.report.status, Report.Status.PENDING)
        self.assertEqual(self.report.admin_note, '신고자에게 무슨 권리인지 물어봤다. 답 기다리는 중')
        self.assertIsNone(self.report.resolved_at, '아직 처리한 게 아니다')
        self.assertIsNone(self.report.resolved_by)
        self.assertEqual(self.coord.status, Coordinate.Status.APPROVED)

    def test_대기_중인_메모가_화면에_보인다(self):
        self.누른다('note', admin_note='신고자에게 물어봤다')

        html = self.client.get(reverse('admin_panel:report_list')).content.decode()
        self.assertIn('신고자에게 물어봤다', html,
                      '안 보이면 남긴 의미가 없다. 또 잊힌다')

    # ---------- 숨김은 지움이 아니다 ----------

    def test_숨긴_글은_작성자에게는_보인다(self):
        """되돌릴 수 있어야 한다. 아예 지우면 잘못 숨겼을 때 손쓸 수가 없다."""
        self.누른다('resolve')

        self.client.logout()
        self.login(self.owner)
        res = self.client.get(reverse('coordinates:detail', args=[self.coord.pk]))
        self.assertEqual(res.status_code, 200)

        self.assertTrue(Coordinate.objects.filter(pk=self.coord.pk).exists(),
                        '글 자체가 사라지면 안 된다')

    def test_숨긴_글은_목록에서_빠진다(self):
        self.누른다('resolve')

        self.client.logout()
        html = self.client.get(reverse('coordinates:list')).content.decode()
        self.assertNotIn('신고당한 글', html)

    # ---------- 댓글 신고 ----------

    def test_댓글_신고를_받아들이면_댓글이_지워진다(self):
        comment = Comment.objects.create(
            coordinate=self.coord, author=self.owner, content='나쁜 댓글')
        r = Report.objects.create(
            reporter=self.make_user(nickname='댓글신고자'),
            comment=comment,
            reason=Report.Reason.INAPPROPRIATE,
        )
        self.login(self.staff)
        self.client.post(reverse('admin_panel:resolve_report', args=[r.pk]),
                         {'action': 'resolve'})

        comment.refresh_from_db()
        self.assertTrue(comment.is_deleted)
        self.assertNotIn('나쁜 댓글', comment.content)
        self.coord.refresh_from_db()
        self.assertEqual(self.coord.status, Coordinate.Status.APPROVED,
                         '댓글 신고인데 글이 숨으면 안 된다')

    # ---------- 권한 ----------

    def test_운영자가_아니면_못_누른다(self):
        self.login(self.make_user(nickname='지나가던사람'))
        self.client.post(self.url, {'action': 'resolve'})

        self.report.refresh_from_db()
        self.coord.refresh_from_db()
        self.assertEqual(self.report.status, Report.Status.PENDING)
        self.assertEqual(self.coord.status, Coordinate.Status.APPROVED)

    def test_로그인_안_하면_못_누른다(self):
        self.client.post(self.url, {'action': 'resolve'})

        self.report.refresh_from_db()
        self.assertEqual(self.report.status, Report.Status.PENDING)

    def test_GET_으로는_안_바뀐다(self):
        """주소만 눌러서 글이 숨으면 안 된다."""
        self.login(self.staff)
        self.client.get(self.url)

        self.report.refresh_from_db()
        self.coord.refresh_from_db()
        self.assertEqual(self.report.status, Report.Status.PENDING)
        self.assertEqual(self.coord.status, Coordinate.Status.APPROVED)

    # ---------- 화면 ----------

    def test_목록에_세_버튼이_다_있다(self):
        self.login(self.staff)
        html = self.client.get(reverse('admin_panel:report_list')).content.decode()
        for v in ('value="resolve"', 'value="close"', 'value="dismiss"'):
            self.assertIn(v, html)
        self.assertIn('버섯으로 바꿔주세요', html, '신고 내용이 보여야 판단할 수 있다')
