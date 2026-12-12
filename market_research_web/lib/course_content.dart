import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'features/settings/settings_bloc.dart';

/// Restricted Markdown: no executable HTML, external embeds or links.
class CourseContent extends StatelessWidget {
  const CourseContent({super.key, required this.source});
  final String source;
  List<TextSpan> spans(String value) {
    final result = <TextSpan>[];
    var end = 0;
    for (final match in RegExp(r'\*\*([^*]+)\*\*|\*([^*]+)\*').allMatches(value)) {
      result.add(TextSpan(text: value.substring(end, match.start)));
      result.add(TextSpan(
          text: match.group(1) ?? match.group(2),
          style: TextStyle(
              fontWeight: match.group(1) != null ? FontWeight.bold : null,
              fontStyle: match.group(2) != null ? FontStyle.italic : null)));
      end = match.end;
    }
    result.add(TextSpan(text: value.substring(end)));
    return result;
  }

  @override
  Widget build(BuildContext context) =>
      Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        for (final line in source.split('\n'))
          Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: line.trim().isEmpty
                  ? const SizedBox(height: 6)
                  : Text.rich(
                      TextSpan(
                          children: spans(line.startsWith('## ')
                              ? line.substring(3)
                              : line.startsWith('# ')
                                  ? line.substring(2)
                                  : line.startsWith('- ')
                                      ? '• ${line.substring(2)}'
                                      : line)),
                      style: line.startsWith('# ')
                          ? Theme.of(context).textTheme.headlineSmall
                          : line.startsWith('## ')
                              ? Theme.of(context).textTheme.titleLarge
                              : null)),
      ]);
}

class HybridCourseEditor extends StatefulWidget {
  const HybridCourseEditor({super.key, required this.controller});
  final TextEditingController controller;
  @override
  State<HybridCourseEditor> createState() => _HybridCourseEditorState();
}

class _HybridCourseEditorState extends State<HybridCourseEditor> {
  void format(String before, String after) {
    final c = widget.controller;
    final selection = c.selection;
    final start = selection.isValid ? selection.start : c.text.length;
    final end = selection.isValid ? selection.end : c.text.length;
    final selected = c.text.substring(start, end);
    final insertion = before + selected + after;
    c.value = TextEditingValue(
        text: c.text.replaceRange(start, end, insertion),
        selection: TextSelection.collapsed(offset: start + insertion.length));
    context.read<EditorBloc>().add(const PreviewChanged(false));
  }

  @override
  Widget build(BuildContext context) {
    final preview = context.select((EditorBloc b) => b.state.preview);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      const Text('Course information page', style: TextStyle(fontWeight: FontWeight.bold)),
      Wrap(spacing: 4, children: [
        IconButton(
            tooltip: 'Bold',
            onPressed: () => format('**', '**'),
            icon: const Icon(Icons.format_bold)),
        IconButton(
            tooltip: 'Italic',
            onPressed: () => format('*', '*'),
            icon: const Icon(Icons.format_italic)),
        TextButton(onPressed: () => format('\n# ', ''), child: const Text('H1')),
        TextButton(onPressed: () => format('\n## ', ''), child: const Text('H2')),
        IconButton(
            tooltip: 'Bullet list',
            onPressed: () => format('\n- ', ''),
            icon: const Icon(Icons.format_list_bulleted)),
        IconButton(
            tooltip: 'Numbered list',
            onPressed: () => format('\n1. ', ''),
            icon: const Icon(Icons.format_list_numbered)),
        TextButton.icon(
            onPressed: () => context.read<EditorBloc>().add(PreviewChanged(!preview)),
            icon: Icon(preview ? Icons.edit : Icons.visibility),
            label: Text(preview ? 'Edit' : 'Preview')),
      ]),
      if (preview)
        Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
                border: Border.all(color: Colors.grey), borderRadius: BorderRadius.circular(8)),
            child: CourseContent(source: widget.controller.text))
      else
        TextFormField(
            controller: widget.controller,
            minLines: 6,
            maxLines: 12,
            maxLength: 20000,
            decoration: const InputDecoration(
                hintText:
                    'Write the course introduction, requirements, outcomes and other details. Markdown supported.')),
    ]);
  }
}
