import 'features/settings/settings_bloc.dart';
import 'features/dashboard/dashboard_bloc.dart';
import 'features/dashboard/section_refresh.dart';
import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'research_bloc.dart';
import 'course_content.dart';

class CourseSettings extends StatefulWidget {
  const CourseSettings({super.key});
  @override
  State<CourseSettings> createState() => _CourseSettingsState();
}

class _CourseSettingsState extends State<CourseSettings> {
  late final SettingsBloc bloc = SettingsBloc(context.read<ResearchRepository>(), Catalog.courses)
    ..add(const SettingsRequested());
  @override
  void dispose() {
    bloc.close();
    super.dispose();
  }

  bool get canEdit =>
      MediaQuery.sizeOf(context).width >= 900 &&
      defaultTargetPlatform != TargetPlatform.android &&
      defaultTargetPlatform != TargetPlatform.iOS;
  Future<void> edit([Map? item]) async {
    if (!canEdit) return;
    final label = TextEditingController(text: item?['label']?.toString() ?? '');
    final topics = TextEditingController(text: (item?['topics'] as List?)?.join('\n') ?? '');
    final content = TextEditingController(text: item?['content']?.toString() ?? '');
    final enabled = item?['active'] == true || item == null;
    final form = GlobalKey<FormState>();
    final payload = await showDialog<Map<String, dynamic>>(
        context: context,
        builder: (ctx) => BlocProvider(
            create: (_) => EditorBloc(enabled: enabled),
            child: BlocBuilder<EditorBloc, EditorState>(
                builder: (ctx, state) => AlertDialog(
                      title: Text(item == null ? 'Add course' : 'Edit course'),
                      content: SizedBox(
                          width: 520,
                          child: SingleChildScrollView(
                              child: Form(
                                  key: form,
                                  child: Column(mainAxisSize: MainAxisSize.min, children: [
                                    TextFormField(
                                        controller: label,
                                        maxLength: 120,
                                        decoration:
                                            const InputDecoration(labelText: 'Course name'),
                                        validator: (v) => (v ?? '').trim().length < 2
                                            ? 'Enter a course name'
                                            : null),
                                    TextFormField(
                                        controller: topics,
                                        minLines: 4,
                                        maxLines: 8,
                                        decoration: const InputDecoration(
                                            labelText: 'Learning topics (one per line)'),
                                        validator: (v) => (v ?? '').trim().isEmpty
                                            ? 'Enter learning topics'
                                            : null),
                                    HybridCourseEditor(controller: content),
                                    SwitchListTile(
                                        title: const Text('Visible in public survey'),
                                        value: state.enabled,
                                        onChanged: (v) =>
                                            ctx.read<EditorBloc>().add(VisibilityChanged(v))),
                                  ])))),
                      actions: [
                        TextButton(
                            onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
                        FilledButton(
                            onPressed: () {
                              if (form.currentState!.validate())
                                Navigator.pop(ctx, {
                                  'label': label.text.trim(),
                                  'topics': topics.text
                                      .split('\n')
                                      .map((v) => v.trim())
                                      .where((v) => v.isNotEmpty)
                                      .toList(),
                                  'content': content.text,
                                  'active': state.enabled
                                });
                            },
                            child: const Text('Save course'))
                      ],
                    ))));
    label.dispose();
    topics.dispose();
    content.dispose();
    if (!mounted || payload == null || !canEdit) return;
    bloc.add(SettingsSaved(payload, id: item?['key']?.toString()));
  }

  void view(Map item) {
    showDialog<void>(
        context: context,
        builder: (ctx) => AlertDialog(
              title: Text(item['label'].toString()),
              content: SizedBox(
                  width: 520,
                  child: SingleChildScrollView(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    CourseContent(source: item['content']?.toString() ?? ''),
                    const Text('Learning topics', style: TextStyle(fontWeight: FontWeight.bold)),
                    for (final topic in item['topics'] as List) Text('• $topic'),
                  ]))),
              actions: [
                TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close'))
              ],
            ));
  }

  @override
  Widget build(BuildContext context) => SectionRefresh(
      section: Section.settings,
      onRefresh: () => bloc.add(const SettingsRequested()),
      child: BlocBuilder<SettingsBloc, SettingsState>(
          bloc: bloc,
          builder: (context, state) {
            final items = state.items;
            final busy = state.busy;
            final error = state.error;
            return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              const Text(
                  'Manage public course choices. Existing survey responses are retained when a course is hidden or renamed.'),
              const SizedBox(height: 12),
              if (!canEdit) const Text('Read-only on mobile. Use a computer to edit courses.'),
              Wrap(spacing: 8, children: [
                if (canEdit)
                  FilledButton.icon(
                      onPressed: busy ? null : () => edit(),
                      icon: const Icon(Icons.add),
                      label: const Text('Add course'))
              ]),
              if (busy) const LinearProgressIndicator(),
              if (error != null) Text(error),
              for (final item in items)
                Card(
                    child: ListTile(
                        onTap: () => view(item as Map),
                        title: Text(item['label'].toString()),
                        subtitle: Text(
                            '${item['active'] == true ? 'Active' : 'Hidden'} • ${(item['topics'] as List).length} topics'),
                        trailing: canEdit
                            ? IconButton(
                                tooltip: 'Edit course',
                                icon: const Icon(Icons.edit_outlined),
                                onPressed: busy ? null : () => edit(item as Map))
                            : const Icon(Icons.visibility_outlined))),
            ]);
          }));
}
