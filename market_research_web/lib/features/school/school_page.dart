import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:http/http.dart' as http;
import 'package:url_launcher/url_launcher.dart';

import '../../core/theme/ithute_theme.dart';
import 'school_bloc.dart';

class SchoolApp extends StatelessWidget {
  const SchoolApp({super.key, this.client});
  final http.Client? client;

  @override
  Widget build(BuildContext context) => BlocProvider(
    create: (_) => SchoolBloc(SchoolClient(client ?? http.Client()))..add(OpenSchool()),
    child: MaterialApp(debugShowCheckedModeBanner: false, theme: buildIthuteTheme(),
        title: 'Ithute Tutor · School', home: const SchoolPage()),
  );
}

class SchoolPage extends StatefulWidget {
  const SchoolPage({super.key});
  @override
  State<SchoolPage> createState() => _SchoolPageState();
}

class _SchoolPageState extends State<SchoolPage> {
  int section = 0;
  void send(SchoolEvent event) => context.read<SchoolBloc>().add(event);

  Widget tile(String title, String detail, {IconData icon = Icons.menu_book_outlined}) =>
      Card(child: ListTile(leading: Icon(icon, color: teal), title: Text(title),
          subtitle: detail.isEmpty ? null : Text(detail)));

  Future<void> answer(Json task) async {
    final input = TextEditingController();
    final value = await showDialog<String>(context: context, builder: (ctx) =>
      AlertDialog(scrollable: true, title: Text(task['title']), content: Column(children: [
        Text(task['instructions'] ?? ''),
        TextField(controller: input, maxLength: 8000, minLines: 3, maxLines: 8,
            decoration: const InputDecoration(labelText: 'Your answer')),
      ]), actions: [
        TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
        FilledButton(onPressed: () {
          if (input.text.trim().isNotEmpty) Navigator.pop(ctx, input.text.trim());
        }, child: const Text('Submit')),
      ]));
    input.dispose();
    if (mounted && value != null) send(SubmitWork(task['id'], value));
  }

  List<Widget> learner(Json child, bool own, String school) {
    final attendance = child['attendance'] as Json? ?? {};
    final items = <Widget>[
      Padding(padding: const EdgeInsets.symmetric(vertical: 12),
          child: Text(child['name'] ?? 'My learning', style: Theme.of(context).textTheme.titleLarge)),
    ];
    if (section == 0) {
      items.add(tile('Attendance', attendance.isEmpty ? 'No register entries' :
          attendance.entries.map((e) => '${e.key} ${e.value}').join(' · '), icon: Icons.today));
      items.add(tile('Outstanding fees', "${child['currency']} ${child['fee_balance']}",
          icon: Icons.receipt_long_outlined));
      for (final entry in rows(child['schedule'])) {
        items.add(tile(entry['subject'], "${entry['day']} · ${entry['time']} · ${entry['room'] ?? 'Room pending'}"));
      }
      for (final report in rows(child['reports'])) {
        final path = "/api/academic/report-cards/${child['student_id']}/pdf?term_id=${report['id']}&school_id=$school";
        items.add(Card(child: ListTile(leading: const Icon(Icons.picture_as_pdf_outlined),
            title: Text("${report['name']} · ${report['start']}"), subtitle: const Text('Download report'),
            onTap: () => launchUrl(Uri.base.resolve(path), webOnlyWindowName: '_blank'))));
      }
    } else {
      for (final task in rows(child['assignments'])) {
        final matches = rows(child['submissions']).where((s) => s['assignment_id'] == task['id']);
        final latest = matches.isEmpty ? null : matches.first;
        items.add(Card(child: ExpansionTile(title: Text(task['title']),
          subtitle: Text(latest?['status'] ?? 'Awaiting submission'),
          childrenPadding: const EdgeInsets.all(16), children: [
            Text(task['instructions'] ?? ''),
            if (task['due_at'] != null) Text("Due ${task['due_at']}"),
            if (latest?['score'] != null) Text("Score ${latest?['score']} / ${task['max_score']}"),
            if (latest?['feedback'] != null) Text(latest!['feedback']),
            if (own && (latest == null || task['allow_resubmission'] == true))
              FilledButton(onPressed: () => answer(task), child: Text(latest == null ? 'Answer' : 'Resubmit')),
          ])));
      }
      for (final lesson in rows(child['lessons'])) {
        items.add(Card(child: ExpansionTile(title: Text(lesson['title']),
            childrenPadding: const EdgeInsets.all(16), children: [
              Text(lesson['summary'] ?? ''), Text(lesson['body'] ?? ''),
            ])));
      }
      for (final plan in rows(child['study_plans'])) {
        items.add(tile(plan['title'], rows(plan['items']).map((i) =>
            "${i['topic'] ?? i['title'] ?? ''} · ${i['action'] ?? ''}").join('\n')));
      }
      if (items.length == 1) items.add(tile('No schoolwork yet', 'Published work will appear here.'));
    }
    return items;
  }

  List<Widget> content(Json p, String school) {
    if (section == 3) {
      if (p['calendarError'] == true || p['years'] == null) {
        return [tile('Calendar unavailable', 'Refresh to try again.')];
      }
      final years = rows(p['years']);
      if (years.isEmpty) {
        return [tile('No calendar yet', 'Your school has not set its dates.')];
      }
      final terms = rows(p['terms']);
      return [
        for (final year in years) ...[
          tile("${year['name']}${year['is_current'] == true ? ' · Current year' : ''}",
              "${year['start_date']} – ${year['end_date']}", icon: Icons.calendar_month),
          for (final term in terms.where((t) => t['academic_year_id'] == year['id']))
            tile("${term['name']}${term['is_closed'] == true ? ' · Closed' : term['is_current'] == true ? ' · Current' : ''}",
                "${term['start_date']} – ${term['end_date']}", icon: Icons.event_outlined),
        ],
      ];
    }
    if (section == 2) {
      final notices = rows(p['notices']);
      return notices.isEmpty ? [tile('No notices', '')] :
          notices.map((n) => tile(n['title'], n['message'], icon: Icons.notifications_none)).toList();
    }
    if (p['portal'] == 'student') return learner(p, true, school);
    if (p['portal'] == 'parent') {
      final children = rows(p['children']);
      if (children.isEmpty) return [tile('No linked learners', 'Contact your school office.')];
      return [for (final child in children) ...learner(child, false, school)];
    }
    if (p['portal'] == 'management') {
      return [
        tile('Enrolled learners', "${p['active_students']}", icon: Icons.groups_outlined),
        tile('Teaching staff', "${p['teachers']}", icon: Icons.badge_outlined),
        tile('Classes', "${p['classes']}"),
        tile('Awaiting marking', "${p['pending_submissions']}"),
        tile('Administration', 'Use the desktop workspace to make changes.'),
      ];
    }
    if (p['portal'] == 'teacher') {
      return [
        tile('Teaching assignments', "${rows(p['teaching_assignments']).length}"),
        tile('Recent work awaiting marking', "${rows(p['pending_marking']).length}"),
        for (final entry in rows(p['schedule']))
          tile(entry['subject'], "${entry['day']} · ${entry['time']} · ${entry['room'] ?? ''}"),
      ];
    }
    return [tile('Staff workspace', 'Check notices or use the desktop workspace.')];
  }

  @override
  Widget build(BuildContext context) => BlocBuilder<SchoolBloc, SchoolState>(builder: (context, s) {
    final p = s.portal;
    final family = p?['portal'] == 'student' || p?['portal'] == 'parent';
    return Scaffold(
      appBar: AppBar(title: const Text('Ithute Tutor'), actions: [
        if (!s.loading && !s.signedOut) ...[
          IconButton(tooltip: 'Refresh', onPressed: () => send(OpenSchool(s.id, section == 3)), icon: const Icon(Icons.refresh)),
          IconButton(tooltip: 'Sign out', onPressed: () => send(LeaveSchool()), icon: const Icon(Icons.logout)),
        ],
      ]),
      body: SafeArea(child: Center(child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 720),
        child: s.loading ? const CircularProgressIndicator() : ListView(
          padding: const EdgeInsets.all(16), children: [
            if (s.signedOut) ...[
              tile('Your school workspace', 'Sign in with your Ithute account.'),
              FilledButton(onPressed: () => launchUrl(Uri.base.resolve('/api/auth/oidc/login?mobile=true'),
                  webOnlyWindowName: '_self'), child: const Text('Sign in')),
            ],
            if (s.message != null) Text(s.message!),
            if (s.schools.isNotEmpty) DropdownButton<String>(
              isExpanded: true, value: s.id, hint: const Text('Select school'),
              items: [for (final m in s.schools) DropdownMenuItem<String>(
                value: m['school_id'], child: Text(m['school']['name'], overflow: TextOverflow.ellipsis))],
              onChanged: (id) {setState(() => section = 0); send(OpenSchool(id));},
            ),
            if (p != null) ...[
              Container(padding: const EdgeInsets.all(20), margin: const EdgeInsets.symmetric(vertical: 12),
                decoration: BoxDecoration(color: ink, borderRadius: BorderRadius.circular(20)),
                child: Text(section == 3 ? 'Academic calendar' : section == 2 ? 'School notices' : section == 1 ? 'Schoolwork' : 'My school',
                  style: const TextStyle(color: Colors.white, fontSize: 24, fontWeight: FontWeight.bold))),
              ...content(p, s.id!),
            ],
          ],
        ),
      ))),
      bottomNavigationBar: p == null ? null : NavigationBar(
        selectedIndex: !family && section > 0 ? section - 1 : section,
        onDestinationSelected: (i) {
          setState(() => section = !family && i > 0 ? i + 1 : i);
          if (section == 3) send(OpenSchool(s.id, true));
        },
        destinations: [
          const NavigationDestination(icon: Icon(Icons.home_outlined), label: 'Home'),
          if (family) const NavigationDestination(icon: Icon(Icons.school_outlined), label: 'Work'),
          const NavigationDestination(icon: Icon(Icons.notifications_none), label: 'Notices'),
          const NavigationDestination(icon: Icon(Icons.calendar_month_outlined), label: 'Calendar'),
        ]),
    );
  });
}
