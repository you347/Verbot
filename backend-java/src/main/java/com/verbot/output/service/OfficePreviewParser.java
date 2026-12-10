package com.verbot.output.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.output.dto.response.OutputPreviewData.DocxBlock;
import com.verbot.output.dto.response.OutputPreviewData.DocxPreview;
import com.verbot.output.dto.response.OutputPreviewData.Limits;
import com.verbot.output.dto.response.OutputPreviewData.XlsxPreview;
import com.verbot.output.dto.response.OutputPreviewData.XlsxSheet;

import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.Node;
import org.w3c.dom.NodeList;
import org.xml.sax.ErrorHandler;
import org.xml.sax.SAXException;
import org.xml.sax.SAXParseException;

import javax.xml.XMLConstants;
import javax.xml.parsers.DocumentBuilder;
import javax.xml.parsers.DocumentBuilderFactory;
import javax.xml.parsers.ParserConfigurationException;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.zip.ZipEntry;
import java.util.zip.ZipException;
import java.util.zip.ZipFile;

/**
 * Office（docx/xlsx）只读结构化预览解析器（D1-3）。
 *
 * <p><b>为什么手写</b>：D1-3 明确不新增依赖（不引 POI/Tika），而预览只需要
 * “段落/标题 + 表格”和“sheet 名 + 单元格矩阵”，JDK 自带的 {@code java.util.zip}
 * 与 JAXP 足够，也避免把整个 Office 生态带进后端。</p>
 *
 * <p><b>安全口径</b>：</p>
 * <ul>
 *   <li>XML 解析禁用 DTD / 外部实体 / XInclude，并启用安全处理（防 XXE）；</li>
 *   <li>zip 只读打开、逐条目读入内存，不落盘；限制条目数、单条目字节、总解压字节，
 *       防 zip bomb；关系目标做前缀/穿越校验；</li>
 *   <li>损坏、加密、旧版 doc/xls、超限一律抛出可读的 40001，不伪造内容。</li>
 * </ul>
 *
 * <p>本类无状态，静态方法可并发调用。</p>
 */
public final class OfficePreviewParser {

    /** 允许预览的 Office 文件本身字节上限（50 MB）。 */
    static final long MAX_FILE_BYTES = 50L * 1024 * 1024;

    /** zip 条目数上限（正常 OOXML 远低于此值）。 */
    static final int MAX_ZIP_ENTRIES = 128;

    /** 单个 zip 条目解压后的字节上限。 */
    static final long MAX_ENTRY_BYTES = 8L * 1024 * 1024;

    /** 一次预览读取的所有条目解压总字节上限。 */
    static final long MAX_TOTAL_UNCOMPRESSED_BYTES = 24L * 1024 * 1024;

    /** docx：正文块（段落+表格）数量上限。 */
    static final int MAX_BLOCKS = 300;

    /** docx：表格行/列上限。 */
    static final int MAX_TABLE_ROWS = 50;

    static final int MAX_TABLE_COLS = 20;

    /** xlsx：sheet 数上限。 */
    static final int MAX_SHEETS = 10;

    /** xlsx：单 sheet 行/列上限。 */
    static final int MAX_SHEET_ROWS = 200;

    static final int MAX_SHEET_COLS = 26;

    /** 单个单元格/表格单元格字符上限。 */
    static final int MAX_CELL_CHARS = 500;

    /** sharedStrings 最多解析多少项（zip 字节上限之外的第二道闸）。 */
    private static final int MAX_SHARED_STRINGS = 20000;

    private static final String W_NS =
            "http://schemas.openxmlformats.org/wordprocessingml/2006/main";

    private static final String S_NS =
            "http://schemas.openxmlformats.org/spreadsheetml/2006/main";

    private static final String R_NS =
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships";

    private static final String PKG_REL_NS =
            "http://schemas.openxmlformats.org/package/2006/relationships";

    private OfficePreviewParser() {
    }

    /** 本次预览生效的上限（随响应返回，前端据此解释截断）。 */
    public static Limits limits() {
        return new Limits(MAX_BLOCKS, MAX_TABLE_ROWS, MAX_TABLE_COLS,
                MAX_SHEETS, MAX_SHEET_ROWS, MAX_SHEET_COLS, MAX_CELL_CHARS);
    }

    // ---------------------------------------------------------------------
    // docx
    // ---------------------------------------------------------------------

    /** 解析 docx 的 word/document.xml：正文段落/标题与表格，按出现顺序输出。 */
    public static DocxPreview parseDocx(Path path) {
        checkFileSize(path);
        try (ZipFile zip = openZip(path)) {
            ZipBudget budget = new ZipBudget();
            Document document = parseXml(budget.read(zip, "word/document.xml"));
            Element body = firstChild(document.getDocumentElement(), W_NS, "body");
            if (body == null) {
                throw invalid("缺少正文（word/document.xml 结构不完整）");
            }

            List<DocxBlock> blocks = new ArrayList<>();
            boolean truncated = false;
            for (Element element : childElements(body, W_NS, null)) {
                String local = localName(element);
                if ("p".equals(local)) {
                    String text = paragraphText(element);
                    if (text.isBlank()) {
                        continue;
                    }
                    if (blocks.size() >= MAX_BLOCKS) {
                        truncated = true;
                        break;
                    }
                    blocks.add(new DocxBlock("paragraph", text, paragraphStyle(element), null));
                } else if ("tbl".equals(local)) {
                    if (blocks.size() >= MAX_BLOCKS) {
                        truncated = true;
                        break;
                    }
                    TableResult table = readTable(element);
                    blocks.add(new DocxBlock("table", null, null, table.rows()));
                    truncated |= table.truncated();
                }
            }
            return new DocxPreview(blocks, truncated);
        } catch (BusinessException e) {
            throw e;
        } catch (ZipException e) {
            throw invalid("文件损坏或不是有效的 Office 文档");
        } catch (IOException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "读取产出文件失败");
        }
    }

    /** 段落文本：只取 w:t / w:tab / w:br，忽略非 WordprocessingML 命名空间节点。 */
    private static String paragraphText(Element paragraph) {
        StringBuilder text = new StringBuilder();
        collectText(paragraph, text);
        return text.toString().strip();
    }

    private static void collectText(Node node, StringBuilder text) {
        NodeList children = node.getChildNodes();
        for (int i = 0; i < children.getLength(); i++) {
            Node child = children.item(i);
            if (!(child instanceof Element element) || !W_NS.equals(element.getNamespaceURI())) {
                continue;
            }
            switch (localName(element)) {
                case "t" -> text.append(element.getTextContent());
                case "tab" -> text.append('\t');
                case "br", "cr" -> text.append('\n');
                // 批注/删除修订不是正文，跳过；其余容器继续下钻
                case "del", "instrText" -> {
                }
                default -> collectText(element, text);
            }
        }
    }

    /** 段落样式名（w:pPr/w:pStyle/@w:val）；无样式返回 null。 */
    private static String paragraphStyle(Element paragraph) {
        Element properties = firstChild(paragraph, W_NS, "pPr");
        if (properties == null) {
            return null;
        }
        Element style = firstChild(properties, W_NS, "pStyle");
        if (style == null) {
            return null;
        }
        String value = style.getAttributeNS(W_NS, "val");
        if (value == null || value.isBlank()) {
            value = style.getAttribute("w:val");
        }
        return value == null || value.isBlank() ? null : value;
    }

    private record TableResult(List<List<String>> rows, boolean truncated) {
    }

    /** 表格：直接 w:tr / w:tc 子节点，行列与单元格字符均受上限约束。 */
    private static TableResult readTable(Element table) {
        List<List<String>> rows = new ArrayList<>();
        boolean truncated = false;
        for (Element tr : childElements(table, W_NS, "tr")) {
            if (rows.size() >= MAX_TABLE_ROWS) {
                truncated = true;
                break;
            }
            List<String> cells = new ArrayList<>();
            for (Element tc : childElements(tr, W_NS, "tc")) {
                if (cells.size() >= MAX_TABLE_COLS) {
                    truncated = true;
                    break;
                }
                String text = cellText(tc);
                if (text.length() > MAX_CELL_CHARS) {
                    text = text.substring(0, MAX_CELL_CHARS);
                    truncated = true;
                }
                cells.add(text);
            }
            rows.add(cells);
        }
        return new TableResult(rows, truncated);
    }

    /** 单元格内多个段落以换行连接。 */
    private static String cellText(Element cell) {
        List<String> paragraphs = new ArrayList<>();
        for (Element p : childElements(cell, W_NS, "p")) {
            paragraphs.add(paragraphText(p));
        }
        return String.join("\n", paragraphs).strip();
    }

    // ---------------------------------------------------------------------
    // xlsx
    // ---------------------------------------------------------------------

    /** 解析 xlsx：workbook sheet 名 + 每 sheet 单元格矩阵（公式保留原文，不求值）。 */
    public static XlsxPreview parseXlsx(Path path) {
        checkFileSize(path);
        try (ZipFile zip = openZip(path)) {
            ZipBudget budget = new ZipBudget();
            Document workbook = parseXml(budget.read(zip, "xl/workbook.xml"));
            Map<String, String> relationships = readWorkbookRelationships(zip, budget);
            SharedStrings sharedStrings = readSharedStrings(zip, budget);

            Element sheetsElement = firstChild(workbook.getDocumentElement(), S_NS, "sheets");
            List<Element> sheetElements = sheetsElement == null
                    ? List.of()
                    : childElements(sheetsElement, S_NS, "sheet");

            boolean sheetsTruncated = sheetElements.size() > MAX_SHEETS;
            List<XlsxSheet> sheets = new ArrayList<>();
            int limit = Math.min(sheetElements.size(), MAX_SHEETS);
            for (int i = 0; i < limit; i++) {
                Element sheet = sheetElements.get(i);
                String name = sheet.getAttribute("name");
                if (name == null || name.isBlank()) {
                    name = "Sheet" + (i + 1);
                }
                String relationshipId = sheet.getAttributeNS(R_NS, "id");
                if (relationshipId == null || relationshipId.isBlank()) {
                    relationshipId = sheet.getAttribute("r:id");
                }
                String target = relationships.get(relationshipId);
                if (target == null) {
                    throw invalid("sheet「" + name + "」缺少关系定义");
                }
                Document sheetDocument = parseXml(budget.read(zip, resolveWorkbookPart(target)));
                SheetResult result = readSheet(sheetDocument, sharedStrings.values());
                // 共享字符串表本身被截断时，单元格可能缺字 —— 如实标记截断
                sheets.add(new XlsxSheet(name, result.rows(),
                        result.truncated() || sharedStrings.truncated()));
            }
            return new XlsxPreview(sheets, sheetsTruncated);
        } catch (BusinessException e) {
            throw e;
        } catch (ZipException e) {
            throw invalid("文件损坏或不是有效的 Office 文档");
        } catch (IOException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "读取产出文件失败");
        }
    }

    /** workbook.xml.rels：rId → Target；缺失或损坏按文件损坏处理。 */
    private static Map<String, String> readWorkbookRelationships(ZipFile zip, ZipBudget budget)
            throws IOException {
        Document relationships = parseXml(
                budget.read(zip, "xl/_rels/workbook.xml.rels"));
        Map<String, String> result = new LinkedHashMap<>();
        for (Element relationship : childElements(
                relationships.getDocumentElement(), PKG_REL_NS, "Relationship")) {
            String id = relationship.getAttribute("Id");
            String target = relationship.getAttribute("Target");
            if (id != null && !id.isBlank() && target != null && !target.isBlank()) {
                result.put(id, target);
            }
        }
        return result;
    }

    /**
     * 关系 Target 归一化为 zip 内绝对条目名。
     *
     * <p>OPC 允许 `/xl/...`（绝对）与 `worksheets/...`（相对 workbook.xml 所在目录）两种写法。
     * 这里统一为 `xl/...`，并拒绝 `..`、盘符、双斜杠等可疑目标（不解压落盘，但仍防越界读取）。</p>
     */
    private static String resolveWorkbookPart(String target) {
        String normalized = target.trim().replace('\\', '/');
        while (normalized.startsWith("/")) {
            normalized = normalized.substring(1);
        }
        if (!normalized.startsWith("xl/")) {
            normalized = "xl/" + normalized;
        }
        if (normalized.contains("..") || normalized.contains(":")
                || normalized.contains("//") || !normalized.startsWith("xl/")) {
            throw invalid("workbook 关系目标非法");
        }
        return normalized;
    }

    /** 可选 sharedStrings.xml；字符串索引表，最多解析 {@value #MAX_SHARED_STRINGS} 项。 */
    private static SharedStrings readSharedStrings(ZipFile zip, ZipBudget budget) throws IOException {
        if (zip.getEntry("xl/sharedStrings.xml") == null) {
            return new SharedStrings(List.of(), false);
        }
        Document document = parseXml(budget.read(zip, "xl/sharedStrings.xml"));
        List<String> strings = new ArrayList<>();
        boolean truncated = false;
        for (Element item : childElements(document.getDocumentElement(), S_NS, "si")) {
            if (strings.size() >= MAX_SHARED_STRINGS) {
                truncated = true;
                break;
            }
            StringBuilder text = new StringBuilder();
            collectSheetText(item, text);
            String value = text.toString();
            strings.add(value.length() > MAX_CELL_CHARS
                    ? value.substring(0, MAX_CELL_CHARS) : value);
        }
        return new SharedStrings(strings, truncated);
    }

    private record SharedStrings(List<String> values, boolean truncated) {
    }

    private static void collectSheetText(Node node, StringBuilder text) {
        NodeList children = node.getChildNodes();
        for (int i = 0; i < children.getLength(); i++) {
            Node child = children.item(i);
            if (!(child instanceof Element element) || !S_NS.equals(element.getNamespaceURI())) {
                continue;
            }
            if ("t".equals(localName(element))) {
                text.append(element.getTextContent());
            } else {
                collectSheetText(element, text);
            }
        }
    }

    private record SheetResult(List<List<String>> rows, boolean truncated) {
    }

    /** 单元格矩阵：按 ref 对齐列，裁掉行尾空单元格与尾部空行，行列/字符受上限约束。 */
    private static SheetResult readSheet(Document sheetDocument, List<String> sharedStrings) {
        Element sheetData = firstChild(sheetDocument.getDocumentElement(), S_NS, "sheetData");
        if (sheetData == null) {
            return new SheetResult(List.of(), false);
        }
        List<List<String>> rows = new ArrayList<>();
        boolean truncated = false;
        for (Element row : childElements(sheetData, S_NS, "row")) {
            if (rows.size() >= MAX_SHEET_ROWS) {
                truncated = true;
                break;
            }
            Map<Integer, String> cells = new TreeMap<>();
            for (Element cell : childElements(row, S_NS, "c")) {
                int column = columnIndex(cell.getAttribute("r"), cells.size());
                if (column < 0 || column >= MAX_SHEET_COLS) {
                    truncated = true;
                    continue;
                }
                String value = cellValue(cell, sharedStrings);
                if (value.length() > MAX_CELL_CHARS) {
                    value = value.substring(0, MAX_CELL_CHARS);
                    truncated = true;
                }
                cells.put(column, value);
            }
            int width = cells.isEmpty() ? 0 : cells.keySet().stream().mapToInt(Integer::intValue).max().orElse(0) + 1;
            if (width == 0) {
                // 空行也占一行，保留以维持行数语义（预览里就是空行）
                rows.add(new ArrayList<>());
                continue;
            }
            List<String> values = new ArrayList<>(width);
            for (int i = 0; i < width; i++) {
                values.add(cells.getOrDefault(i, ""));
            }
            while (!values.isEmpty() && values.get(values.size() - 1).isEmpty()) {
                values.remove(values.size() - 1);
            }
            rows.add(values);
        }
        while (!rows.isEmpty() && rows.get(rows.size() - 1).isEmpty()) {
            rows.remove(rows.size() - 1);
        }
        return new SheetResult(rows, truncated);
    }

    /** 单元格值：公式优先且保留 `=原文`（不求值）；支持 inlineStr / sharedStrings / 布尔等。 */
    private static String cellValue(Element cell, List<String> sharedStrings) {
        Element formula = firstChild(cell, S_NS, "f");
        if (formula != null) {
            String expression = formula.getTextContent();
            if (expression != null && !expression.isBlank()) {
                return expression.startsWith("=") ? expression : "=" + expression;
            }
            // 共享公式的从属单元格没有公式文本，退回缓存值
        }

        String type = cell.getAttribute("t");
        if ("inlineStr".equals(type)) {
            Element inline = firstChild(cell, S_NS, "is");
            if (inline == null) {
                return "";
            }
            StringBuilder text = new StringBuilder();
            collectSheetText(inline, text);
            return text.toString();
        }

        Element valueElement = firstChild(cell, S_NS, "v");
        String value = valueElement == null ? "" : valueElement.getTextContent();
        if (value == null) {
            return "";
        }
        if ("s".equals(type)) {
            try {
                int index = Integer.parseInt(value.trim());
                return index >= 0 && index < sharedStrings.size() ? sharedStrings.get(index) : "";
            } catch (NumberFormatException e) {
                return "";
            }
        }
        if ("b".equals(type)) {
            return "1".equals(value.trim()) ? "TRUE" : "FALSE";
        }
        return value;
    }

    /**
     * 单元格引用（如 C12）→ 0 基列号；无 ref 时按出现顺序。
     * 非法引用返回 -1（该单元格按截断处理，不猜测位置）。
     */
    private static int columnIndex(String reference, int fallback) {
        if (reference == null || reference.isBlank()) {
            return fallback;
        }
        int column = 0;
        int letters = 0;
        for (int i = 0; i < reference.length(); i++) {
            char c = Character.toUpperCase(reference.charAt(i));
            if (c >= 'A' && c <= 'Z') {
                column = column * 26 + (c - 'A' + 1);
                letters++;
            } else {
                break;
            }
        }
        return letters == 0 ? -1 : column - 1;
    }

    // ---------------------------------------------------------------------
    // zip / XML 公共设施
    // ---------------------------------------------------------------------

    private static ZipFile openZip(Path path) throws IOException {
        try {
            return new ZipFile(path.toFile());
        } catch (ZipException e) {
            throw invalid("文件损坏或不是有效的 Office 文档（zip 无法打开）");
        }
    }

    private static void checkFileSize(Path path) {
        long size;
        try {
            size = Files.size(path);
        } catch (IOException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "无法读取产出文件大小");
        }
        if (size > MAX_FILE_BYTES) {
            throw invalid("文件超过 50 MB 预览上限");
        }
    }

    /** 一次预览的 zip 读取预算：条目数、单条目、总解压字节；不解压落盘。 */
    private static final class ZipBudget {

        private long remaining = MAX_TOTAL_UNCOMPRESSED_BYTES;

        byte[] read(ZipFile zip, String name) throws IOException {
            if (zip.size() > MAX_ZIP_ENTRIES) {
                throw invalid("压缩包条目过多（超过 " + MAX_ZIP_ENTRIES + "）");
            }
            ZipEntry entry = zip.getEntry(name);
            if (entry == null || entry.isDirectory()) {
                throw invalid("缺少内部部件 " + name + "（不是有效的 OOXML）");
            }
            long declared = entry.getSize();
            if (declared > MAX_ENTRY_BYTES) {
                throw invalid("内部部件 " + name + " 解压后过大");
            }
            try (InputStream in = zip.getInputStream(entry)) {
                ByteArrayOutputStream out = new ByteArrayOutputStream(
                        declared > 0 ? (int) Math.min(declared, 1024 * 1024) : 8192);
                byte[] buffer = new byte[8192];
                long total = 0;
                int read;
                while ((read = in.read(buffer)) > 0) {
                    total += read;
                    if (total > MAX_ENTRY_BYTES) {
                        throw invalid("内部部件 " + name + " 解压后过大");
                    }
                    remaining -= read;
                    if (remaining < 0) {
                        throw invalid("压缩包解压总量超过预览上限");
                    }
                    out.write(buffer, 0, read);
                }
                return out.toByteArray();
            }
        }
    }

    /** 安全 XML 解析：禁用 DTD/外部实体/XInclude，解析错误即失败（不输出到 stderr）。 */
    private static Document parseXml(byte[] xml) {
        try {
            DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
            factory.setNamespaceAware(true);
            factory.setXIncludeAware(false);
            factory.setExpandEntityReferences(false);
            factory.setFeature(XMLConstants.FEATURE_SECURE_PROCESSING, true);
            factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
            factory.setFeature("http://xml.org/sax/features/external-general-entities", false);
            factory.setFeature("http://xml.org/sax/features/external-parameter-entities", false);
            factory.setFeature(
                    "http://apache.org/xml/features/nonvalidating/load-external-dtd", false);
            factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_DTD, "");
            factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_SCHEMA, "");

            DocumentBuilder builder = factory.newDocumentBuilder();
            builder.setErrorHandler(new ErrorHandler() {
                @Override
                public void warning(SAXParseException exception) {
                    // 警告不阻断；仅记录到调用方日志的成本高于价值
                }

                @Override
                public void error(SAXParseException exception) throws SAXException {
                    throw exception;
                }

                @Override
                public void fatalError(SAXParseException exception) throws SAXException {
                    throw exception;
                }
            });
            return builder.parse(new ByteArrayInputStream(xml));
        } catch (ParserConfigurationException e) {
            // 安全特性不可用必须失败关闭，不能降级成不设防解析
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "XML 解析器初始化失败");
        } catch (SAXException | IOException e) {
            throw invalid("XML 内容损坏或含不允许的 DTD/外部实体");
        }
    }

    private static String localName(Element element) {
        String local = element.getLocalName();
        return local == null ? element.getNodeName() : local;
    }

    private static Element firstChild(Element parent, String namespace, String localName) {
        for (Element child : childElements(parent, namespace, localName)) {
            return child;
        }
        return null;
    }

    /** 直接子元素列表；name 为 null 时不按名字过滤。 */
    private static List<Element> childElements(Element parent, String namespace, String name) {
        List<Element> result = new ArrayList<>();
        NodeList children = parent.getChildNodes();
        for (int i = 0; i < children.getLength(); i++) {
            Node node = children.item(i);
            if (!(node instanceof Element element)) {
                continue;
            }
            if (namespace != null && !namespace.equals(element.getNamespaceURI())) {
                continue;
            }
            if (name != null && !name.equals(localName(element))) {
                continue;
            }
            result.add(element);
        }
        return result;
    }

    private static BusinessException invalid(String reason) {
        return new BusinessException(ResultCode.PARAM_INVALID,
                "预览失败：" + reason + "。请下载后查看。");
    }
}