using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Drawing.Imaging;

internal static class BuildIcon
{
    private static GraphicsPath Round(float x,float y,float w,float h,float r)
    {
        var path=new GraphicsPath();
        path.AddArc(x,y,r*2,r*2,180,90);path.AddArc(x+w-r*2,y,r*2,r*2,270,90);
        path.AddArc(x+w-r*2,y+h-r*2,r*2,r*2,0,90);path.AddArc(x,y+h-r*2,r*2,r*2,90,90);path.CloseFigure();return path;
    }
    private static Bitmap Draw(int size)
    {
        var bitmap=new Bitmap(size,size,PixelFormat.Format32bppArgb);
        using(var g=Graphics.FromImage(bitmap))
        {
            g.SmoothingMode=SmoothingMode.AntiAlias;g.Clear(Color.Transparent);g.ScaleTransform(size/256f,size/256f);
            using(var background=new LinearGradientBrush(new Point(0,0),new Point(256,256),Color.FromArgb(57,101,248),Color.FromArgb(31,60,171)))
            using(var shape=Round(3,3,250,250,59))g.FillPath(background,shape);
            using(var shade=new SolidBrush(Color.FromArgb(36,255,255,255)))
            using(var shape=Round(31,43,158,126,31))g.FillPath(shade,shape);
            using(var white=new SolidBrush(Color.White))
            using(var shape=Round(44,52,149,105,28))
            {
                g.FillPath(white,shape);g.FillPolygon(white,new PointF[]{new PointF(69,146),new PointF(69,180),new PointF(103,151)});
            }
            using(var teal=new SolidBrush(Color.FromArgb(37,208,180)))
            using(var shape=Round(111,130,101,72,22))
            {
                g.FillPath(teal,shape);g.FillPolygon(teal,new PointF[]{new PointF(174,190),new PointF(195,218),new PointF(195,188)});
            }
            using(var pen=new Pen(Color.FromArgb(52,98,235),9))
            {
                pen.StartCap=LineCap.Round;pen.EndCap=LineCap.Round;
                g.DrawLine(pen,78,98,78,114);g.DrawLine(pen,98,85,98,127);g.DrawLine(pen,118,92,118,120);g.DrawLine(pen,138,82,138,128);g.DrawLine(pen,158,99,158,112);
            }
            using(var pen=new Pen(Color.FromArgb(13,77,96),7))
            {
                pen.StartCap=LineCap.Round;pen.EndCap=LineCap.Round;
                g.DrawLine(pen,137,166,184,166);g.DrawLine(pen,172,155,185,166);g.DrawLine(pen,185,166,172,178);
            }
        }
        return bitmap;
    }
    private static void Main(string[] args)
    {
        int[] sizes={16,24,32,48,64,128,256};byte[][] images=new byte[sizes.Length][];
        for(int i=0;i<sizes.Length;i++)using(var bitmap=Draw(sizes[i]))using(var stream=new MemoryStream())
        {bitmap.Save(stream,ImageFormat.Png);images[i]=stream.ToArray();}
        using(var output=new BinaryWriter(File.Create(args[0])))
        {
            output.Write((ushort)0);output.Write((ushort)1);output.Write((ushort)sizes.Length);int offset=6+16*sizes.Length;
            for(int i=0;i<sizes.Length;i++)
            {output.Write((byte)(sizes[i]==256?0:sizes[i]));output.Write((byte)(sizes[i]==256?0:sizes[i]));output.Write((ushort)0);output.Write((ushort)1);output.Write((ushort)32);output.Write(images[i].Length);output.Write(offset);offset+=images[i].Length;}
            foreach(var image in images)output.Write(image);
        }
        if(args.Length>1)using(var bitmap=Draw(64))bitmap.Save(args[1],ImageFormat.Png);
        if(args.Length>2)using(var bitmap=Draw(256))bitmap.Save(args[2],ImageFormat.Png);
    }
}
